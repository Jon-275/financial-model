"""Preserve the baseline's OOXML objects; transplant authored cell content and share probe formulas."""
import re, sys, zipfile
from copy import deepcopy
from pathlib import Path
from lxml import etree as E
from dashboard import SHEET as REPORT_DATA
from dashboard_package import install_dashboard
import risk_cleanup
import risk_presentation
import risk_workbook
import report_layout
from plan_report import APPENDIX, CONVERSION_DETAIL, INDEX
from targeting import FIRST_TRIAL, LAST_TRIAL
import workbook_layout
import workbook_metadata
import input_order
import native_return_precision
import oregon_combined_credit_path
import oregon_combined_credit_quote
import oregon_combined_credit_search
import oregon_combined_credit_settlement
import oregon_sampled_cpi_comparison
import oregon_state_details
import kansas_dated_savings_workbook
from oregon_trial_medicare import SHEET as OREGON_TRIAL_MEDICARE
import input_validation
import ordered_input_layout
from irmaa_history import HISTORY_CHECK_ROW
from workbook_protection import WorksheetProtection
import missouri_brokerage_intake
from workbook_plan import read_plan
import native_risk
import native_layout
import decision_layout
import native_package
import state_catalog
import state_filing
from filing_risk_identity import WORKBOOK_FILING_SCHEMA_CELL
from state_policy import (
    KANSAS_BROKERAGE_PREVIEW_SCHEMAS, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA, KANSAS_MARKET_WORKBOOK_SCHEMAS,
    KANSAS_PREVIEW_SCHEMAS,
    MULTI_STATE_WORKBOOK_SCHEMA,
    WORKBOOK_JURISDICTION_ROW, WORKBOOK_STATE_POLICY_SCHEMA_CELL,
)
from openpyxl.formula.translate import Translator
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

X='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
C='http://schemas.openxmlformats.org/drawingml/2006/chart'
A='http://schemas.openxmlformats.org/drawingml/2006/main'
DRAW='http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing'
PKG='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
def q(n,t): return f'{{{n}}}{t}'
def x(t): return q(X,t)
def read(z,p): return E.fromstring(z.read(p))
def pack(tree): return E.tostring(tree,encoding='UTF-8',xml_declaration=True,standalone=True)

def shared_strings(archive):
    part = 'xl/sharedStrings.xml'
    return [''.join(item.itertext()) for item in read(archive, part)] if part in archive.namelist() else []


def paths(z):
    ws=read(z,'xl/workbook.xml'); rel=read(z,'xl/_rels/workbook.xml.rels'); by_id={r.get('Id'):r.get('Target') for r in rel}
    return {s.get('name'):(lambda p:p[1:] if p.startswith('/') else 'xl/'+p)(by_id[s.get(q(R,'id'))]) for s in ws.find(x('sheets'))}

def main() -> None:
    """Assemble the verified draft into the template while preserving its OOXML objects."""
    base, plan_path, stage, target = map(Path, sys.argv[1:5])
    compiled = read_plan(plan_path)
    compiled.require_template(base)
    plan = compiled.values
    changes = {}
    target.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(base) as src, zipfile.ZipFile(stage) as authored:
        compiled.require_author_receipt(authored.comment)
        sp,ap=paths(src),paths(authored)
        wb=read(src,'xl/workbook.xml'); sheets=wb.find(x('sheets')); rel=read(src,'xl/_rels/workbook.xml.rels'); ct=read(src,'[Content_Types].xml')
        next_sheet=max(int(s.get('sheetId')) for s in sheets)+1
        next_rel=max(int(s.get('Id')[3:]) for s in rel if re.fullmatch(r'rId\d+',s.get('Id')))+1
        next_part=max(int(re.search(r'sheet(\d+).xml',p)[1]) for p in sp.values())+1
        skip = risk_cleanup.retire_legacy(src, wb, rel, ct)
        sst = shared_strings(authored)
        baseline_strings = shared_strings(src)
        orig={n:{c.get('r'):c for c in read(src,sp[n]).iter(x('c'))} for n in ('Inputs','Summary','Projection')}
        styles={'title':('Summary','A1'),'band':('Inputs','A73'),'header':('Inputs','A74'),'note':('Inputs','G53'),
                'label':('Inputs','A53'),'money':('Projection','AW6'),'whole':('Projection','C6'),
                'percent_active':('Inputs','B14'),'percent_input':('Inputs','D14'),
                'input_active':('Inputs','B53'),'input':('Inputs','D53'),'summary_money':('Summary','B27')}
        style_ids={k:orig[n][a].get('s') for k,(n,a) in styles.items()}
        style_root=read(src,'xl/styles.xml'); xfs=style_root.find(x('cellXfs'))
        numfmts=style_root.find(x('numFmts'))
        cent_fmt=max([163]+[int(item.get('numFmtId')) for item in numfmts])+1
        E.SubElement(numfmts,x('numFmt'),numFmtId=str(cent_fmt),formatCode='#,##0.00;(#,##0.00);0.00')
        access_fmt = cent_fmt + 1
        E.SubElement(numfmts, x('numFmt'), numFmtId=str(access_fmt),
                     formatCode='[=126]"Access unconfirmed";0')
        decimal_fmt = access_fmt + 1
        E.SubElement(numfmts, x('numFmt'), numFmtId=str(decimal_fmt), formatCode='0.0000000000')
        numfmts.set('count',str(len(numfmts)))
        for name,source,fmt in [('input','input',1),('input_active','input_active',1),('whole','whole',1),('cents','money',cent_fmt),('published_percent','percent_active',10),
                                ('access_input','input',access_fmt),('access_active','input_active',access_fmt),
                                ('decimal','money',decimal_fmt),('decimal_input','input',cent_fmt),
                                ('report_date','money',14)]:
            xf=deepcopy(xfs[int(style_ids[source] or 0)]); xf.set('numFmtId',str(fmt)); xf.set('applyNumberFormat','1')
            style_ids[name]=str(len(xfs)); xfs.append(xf)
        active_fill, number_formats = report_layout.install_styles(style_root, style_ids)
        if oregon_combined_credit_quote.SHEET in plan['cells']:
            identifier = str(max(int(item.get('numFmtId')) for item in numfmts) + 1)
            E.SubElement(numfmts, x('numFmt'), numFmtId=identifier, formatCode='#,##0.00##')
            numfmts.set('count', str(len(numfmts)))
            style = deepcopy(xfs[int(style_ids['input'])])
            style.set('numFmtId', identifier)
            style.set('applyNumberFormat', '1')
            style_ids['quote_amount_input'] = str(len(xfs))
            xfs.append(style)
            xfs.set('count', str(len(xfs)))
            if oregon_combined_credit_search.SHEET in plan['cells']:
                style = deepcopy(xfs[int(style_ids['money'])])
                style.set('numFmtId', identifier)
                style.set('applyNumberFormat', '1')
                style_ids['quote_amount'] = str(len(xfs))
                xfs.append(style)
                xfs.set('count', str(len(xfs)))
        if oregon_combined_credit_settlement.SHEET in plan['cells']:
            identifier = str(max(int(item.get('numFmtId')) for item in numfmts) + 1)
            E.SubElement(numfmts, x('numFmt'), numFmtId=identifier, formatCode='#,##0.00######')
            numfmts.set('count', str(len(numfmts)))
            style = deepcopy(xfs[int(style_ids['money'])])
            style.set('numFmtId', identifier)
            style.set('applyNumberFormat', '1')
            style_ids['settlement_amount'] = str(len(xfs))
            xfs.append(style)
            xfs.set('count', str(len(xfs)))
        protection = WorksheetProtection(style_root)
        overlay = {}
        revised_sst = []
        if len(sys.argv)>5:
            with zipfile.ZipFile(sys.argv[5]) as revised:
                revised_sst = shared_strings(revised)
                for n,p in paths(revised).items():
                    overlay[n]={c.get('r'):c for c in read(revised,p).iter(x('c'))}
        with_state_policy = f'B{WORKBOOK_JURISDICTION_ROW}' in plan['cells'].get('Inputs', {})
        state_schema = plan['cells'].get('Tax_Tables', {}).get(WORKBOOK_STATE_POLICY_SCHEMA_CELL)
        with_kansas_preview = state_schema in (*KANSAS_PREVIEW_SCHEMAS, *KANSAS_MARKET_WORKBOOK_SCHEMAS)
        with_kansas_brokerage = state_schema in (*KANSAS_BROKERAGE_PREVIEW_SCHEMAS, KANSAS_INVESTED_NATIVE_WORKBOOK_SCHEMA)
        with_shared_kansas = state_schema == state_catalog.KANSAS_WORKBOOK_SCHEMA
        risk_schema = plan['cells'].get('Risk_Data', {}).get('Z2')
        kansas_dated_savings = risk_schema == kansas_dated_savings_workbook.SCHEMA
        sampled_preview = {
            state_catalog.ORDERED_OREGON_SAMPLED_CPI_SCHEMA: oregon_sampled_cpi_comparison.SHEET,
            state_catalog.ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA: oregon_sampled_cpi_comparison.AUTOMATIC_SHEET,
            state_catalog.ORDERED_OREGON_COMMON_CPI_SCHEMA: oregon_sampled_cpi_comparison.AUTOMATIC_SHEET,
            state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA: oregon_sampled_cpi_comparison.AUTOMATIC_SHEET,
        }.get(risk_schema)
        retirement_source = (
            risk_schema == state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA
            and plan['cells'].get('Market_Paths', {}).get(native_return_precision.MARKER_CELL)
                == native_return_precision.MARKER
        )
        missouri_intake = (plan['cells'].get(missouri_brokerage_intake.DETAILS, {})
                           .get(missouri_brokerage_intake.MARKER_CELL) == missouri_brokerage_intake.VERSION)
        if missouri_intake and not retirement_source:
            raise ValueError('Use the shared retirement source for Missouri brokerage intake.')
        private_oregon_annual = kansas_dated_savings or risk_schema in (
            state_catalog.ORDERED_SHARED_OR_KS_LIVE_SCHEMA,
            state_catalog.ORDERED_SHARED_OR_KS_TRIAL_SCHEMA,
            *state_catalog.ORDERED_OR_KS_MEDICARE_SCHEMAS,
            state_catalog.ORDERED_OREGON_SAMPLED_CPI_SCHEMA,
            state_catalog.ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA,
            state_catalog.ORDERED_OREGON_COMMON_CPI_SCHEMA,
            state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA,
        )
        with_kansas_invested_annual = private_oregon_annual or risk_schema in (
            state_catalog.KANSAS_INVESTED_ANNUAL_SCHEMA, state_catalog.KANSAS_INVESTED_TRIAL_SCHEMA,
            state_catalog.KANSAS_INVESTED_STRESS_SCHEMA, state_catalog.KANSAS_INVESTED_SETTLEMENT_SCHEMA,
            state_catalog.ORDERED_FIVE_STATE_INVESTED_NATIVE_SCHEMA,
        )
        if with_kansas_invested_annual:
            for sheet, cells in plan['cells'].items():
                for address, value in cells.items():
                    if isinstance(value, str) and value.startswith('=') and len(value) > 8192:
                        raise ValueError(f'{sheet}!{address} exceeds the Excel formula length limit.')
        with_oregon_preview = state_schema == state_catalog.OREGON_WORKBOOK_SCHEMA or with_shared_kansas
        editor = plan['cells']['Inputs'].get(input_order.MARKER)
        ordered_oregon = editor in oregon_state_details.VERSIONS
        oregon_hours_only = editor in oregon_state_details.PAYROLL_VERSIONS
        with_oregon_ira_credit = editor in oregon_state_details.IRA_EDITOR_VERSIONS
        bound_oregon_credit = risk_schema in (
            state_catalog.ORDERED_COMBINED_CREDIT_BOUND_SCHEMA, state_catalog.ORDERED_COMBINED_CREDIT_LIVE_SPENDING_SCHEMA,
            state_catalog.ORDERED_SHARED_COMBINED_CREDIT_SCHEMA,
            state_catalog.ORDERED_SHARED_CREDIT_CUTOFF_SCHEMA,
            state_catalog.ORDERED_SHARED_CREDIT_TRIAL_SCHEMA,
            state_catalog.ORDERED_SHARED_CREDIT_UPPER_SCHEMA,
            state_catalog.ORDERED_SHARED_OR_KS_LIVE_SCHEMA,
            state_catalog.ORDERED_SHARED_OR_KS_TRIAL_SCHEMA,
            *state_catalog.ORDERED_OR_KS_MEDICARE_SCHEMAS,
            state_catalog.ORDERED_OREGON_SAMPLED_CPI_SCHEMA,
            state_catalog.ORDERED_OREGON_AUTOMATIC_CPI_SCHEMA,
            state_catalog.ORDERED_OREGON_COMMON_CPI_SCHEMA,
            state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA,
        )
        with_oregon_marketplace = with_oregon_preview and all(
            f'B{row}' in plan['cells']['Inputs'] for row in state_catalog.OREGON_MARKETPLACE_INPUT_ROWS
        )
        with_state_catalog = state_schema == state_catalog.WORKBOOK_SCHEMA or with_oregon_preview
        with_multi_state_policy = state_schema == MULTI_STATE_WORKBOOK_SCHEMA or with_state_catalog
        with_state_filing = (plan['cells'].get('Tax_Tables', {}).get(WORKBOOK_FILING_SCHEMA_CELL)
                             == state_filing.FILING_SCHEMA)
        profile_row = input_validation.WORKBOOK_HOUSEHOLD_PROFILE_ROW
        with_single_filing_profile = f'B{profile_row}' in plan['cells'].get('Inputs', {})
        with_irmaa_history = f'B{HISTORY_CHECK_ROW}' in plan['cells'].get('Inputs', {})
        for n,edits in plan['cells'].items():
            new=n not in sp
            if new:
                part=f'xl/worksheets/sheet{next_part}.xml'; rid=f'rId{next_rel}'
                next_part+=1; next_rel+=1
                sa={'name':n,'sheetId':str(next_sheet),q(R,'id'):rid}; next_sheet+=1
                E.SubElement(sheets,x('sheet'),attrib=sa)
                sp[n] = part
                E.SubElement(rel,q(PKG,'Relationship'),Id=rid,Type=R+'/worksheet',Target=part[3:])
                E.SubElement(ct,q(CT,'Override'),PartName='/'+part,ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
                root=E.Element(x('worksheet'),nsmap={None:X,'r':R}); E.SubElement(root,x('dimension'),ref='A1')
                views=E.SubElement(root,x('sheetViews')); view=E.SubElement(views,x('sheetView'),workbookViewId='0',showGridLines='0',zoomScale='90')
                fr='1' if n in {'Funding_Calc','Targeting_Calc',REPORT_DATA} else '5' if n == APPENDIX else '4'
                E.SubElement(view,x('pane'),ySplit=fr,topLeftCell='A'+str(int(fr)+1),activePane='bottomLeft',state='frozen')
                E.SubElement(view,x('selection'),pane='bottomLeft',activeCell='A'+str(int(fr)+1),sqref='A'+str(int(fr)+1))
                E.SubElement(root,x('sheetFormatPr'),defaultRowHeight='16')
                cols=E.SubElement(root,x('cols'))
                for col in range(1,max(column_index_from_string(coordinate_from_string(a)[0]) for a in edits)+1):
                    w=10 if col<=2 and n not in {'Funding_Calc','Targeting_Calc'} else (27 if n=='Checks' and col==9 or n=='Cash_Flow' and col==12 or n=='Healthcare' and col==20 else 19)
                    if n == 'Risk_Settings' and col <= 3: w = (35, 16, 67)[col - 1]
                    if not retirement_source and n == sampled_preview and col <= 3:
                        w = (40, 24, 24)[col - 1]
                    if (not retirement_source and n == OREGON_TRIAL_MEDICARE and col <= 5
                            and risk_schema == state_catalog.ORDERED_OREGON_COMMON_MEDICARE_SCHEMA):
                        w = (40, 32, 24, 24, 36)[col - 1]
                    E.SubElement(cols,x('col'),min=str(col),max=str(col),width=str(w),customWidth='1')
                    if n == 'Cash_Flow' and 30 <= col <= 39:
                        cols[-1].set('hidden', '1')
                E.SubElement(root,x('sheetData'))
            else: part=sp[n]; root=read(src,part)
            if n == 'Summary':
                report_layout.prepare_summary(root)
            data=root.find(x('sheetData'))
            if n == 'Income_Targeting':
                # The template's former sweep is now authored on Conversion Detail.
                for row in list(data):
                    if int(row.get('r')) >= 41:
                        data.remove(row)
            sr=read(authored,ap[n]); staged={c.get('r'):c for c in sr.iter(x('c'))}
            revised_cells = overlay.get(n, {})
            staged.update(revised_cells)
            old={c.get('r'):c for c in data.iter(x('c'))}; rows={int(r.get('r')):r for r in data}; sequence=0
            def obtain(a):
                if a in old: return old[a]
                col,r=coordinate_from_string(a)
                if r not in rows:
                    rows[r]=E.SubElement(data,x('row'),r=str(r))
                    if (new and r in (1,2,4)) or (n=='Inputs' and r in (85,98)):
                        rows[r].set('ht','32' if r in (4,98) or n=='Funding_Calc' else '22'); rows[r].set('customHeight','1')
                cell=E.SubElement(rows[r],x('c'),r=a); old[a]=cell; return cell
            for a,val in edits.items():
                dst=obtain(a); sc=staged.get(a); col,r=coordinate_from_string(a)
                style=plan['styles'].get(n,{}).get(a)
                if new and style=='money' and (col in ('A','B') or n=='Roth_Access' and col in ('C','N','O')): style='whole'
                if n=='Checks' and r>=5 and col in 'CDEFGHKLM': style='cents'
                if n=='Cash_Flow' and r>=5 and col in ('U','Z'): style='cents'
                if n=='Tax_Tables' and col in ('C','D') and (204<=r<=209 or 221<=r<=226): style='published_percent'
                if style and style_ids[style] is not None: dst.set('s',style_ids[style])
                for ch in list(dst):
                    if ch.tag in {x('f'),x('v'),x('is')}: dst.remove(ch)
                dst.attrib.pop('t',None)
                if val=='': continue
                if sc is None: raise ValueError((n,a,'Missing authored cell',val))
                if isinstance(val,str) and val.startswith('='):
                    ff=sc.findtext(x('f'))
                    if ff is None or ff.strip()!=val[1:].strip(): raise ValueError((n,a,ff,val))
                    formula=E.SubElement(dst,x('f')); formula.text=ff.strip()
                    if a in plan['shared'].get(n,{}):
                        ref=plan['shared'][n][a]; end=coordinate_from_string(ref.split(':')[1])[1]
                        # Excel for Mac can discard shared groups that refer to other sheets.
                        if '!' in formula.text:
                            translator = Translator('='+formula.text, origin=a)
                            for i in range(r+1,end+1):
                                address = f'{col}{i}'
                                E.SubElement(obtain(address),x('f')).text = translator.translate_formula(dest=address)[1:]
                        else:
                            formula.set('t','shared'); formula.set('si',str(sequence)); formula.set('ref',ref)
                            for i in range(r+1,end+1): E.SubElement(obtain(f'{col}{i}'),x('f'),t='shared',si=str(sequence))
                            sequence+=1
                elif isinstance(val,str):
                    t=sc.get('t'); value=sc.findtext(x('v')); inline=sc.find(x('is'))
                    strings = revised_sst if a in revised_cells else sst
                    actual=strings[int(value)] if t=='s' else ''.join(inline.itertext()) if inline is not None else value
                    if actual!=val: raise ValueError((n,a,actual,val))
                    dst.set('t','inlineStr'); E.SubElement(E.SubElement(dst,x('is')),x('t')).text=actual
                else:
                    value=sc.findtext(x('v')); assert float(value)==val,(n,a,value,val)
                    E.SubElement(dst,x('v')).text=value
            for r,row in rows.items():
                row[:]=sorted(row,key=lambda c:column_index_from_string(coordinate_from_string(c.get('r'))[0])); row.attrib.pop('spans',None)
            data[:]=[rows[r] for r in sorted(rows)]
            if new and n not in {'Funding_Calc','Targeting_Calc',REPORT_DATA,APPENDIX,INDEX,CONVERSION_DETAIL,risk_workbook.SHEET,risk_presentation.SHEET}:
                merged=E.SubElement(root,x('mergeCells'),count='1')
                E.SubElement(merged,x('mergeCell'),ref='A2:C2' if n == 'Risk_Settings' else 'A2:I2')
            if n=='Projection':
                cols=root.find(x('cols'))
                if cols is not None:
                    E.SubElement(cols,x('col'),min='72',max='84',width='19',customWidth='1')
            max_col=max((coordinate_from_string(a)[0] for a in old),key=column_index_from_string)
            root.find(x('dimension')).set('ref',f'A1:{max_col}{max(rows)}')
            layout_name = native_risk.BASE_LAYOUT.get(n, n)
            workbook_layout.apply_sheet_layout(layout_name, root)
            report_layout.apply(layout_name, root, style_ids, number_formats, active_fill,
                                print_tax_scope='US federal and Kansas taxes.' if with_kansas_preview else None,
                                with_state_policy=with_state_policy, with_multi_state_policy=with_multi_state_policy,
                                with_state_filing=with_state_filing, with_oregon_preview=with_oregon_preview,
                                with_oregon_marketplace=with_oregon_marketplace,
                                with_kansas_brokerage=with_kansas_brokerage)
            native_layout.apply(n, root, style_ids, number_formats, active_fill)
            decision_layout.apply(n, root, style_ids, number_formats, baseline_strings)
            input_validation.apply(n, root, with_state_policy=with_state_policy,
                                   with_single_filing_profile=with_single_filing_profile,
                                   with_irmaa_history=with_irmaa_history,
                                   with_multi_state_policy=with_multi_state_policy,
                                   with_state_filing=with_state_filing or with_kansas_preview,
                                   with_state_catalog=with_state_catalog, with_oregon_preview=with_oregon_preview,
                                   with_oregon_marketplace=with_oregon_marketplace,
                                   with_kansas_preview=with_kansas_preview, with_oregon_state_details=ordered_oregon,
                                   oregon_hours_only=oregon_hours_only, with_oregon_ira_credit=with_oregon_ira_credit,
                                   with_kansas_brokerage=with_kansas_brokerage, with_shared_kansas=with_shared_kansas,
                                   with_kansas_invested_annual=with_kansas_invested_annual, oregon_ira_editor=editor,
                                   group_oregon_coverage=retirement_source)
            if n == input_order.SHEET:
                model_inputs = E.fromstring(changes[sp['Inputs']])
                ordered_input_layout.apply(root, model_inputs, style_ids, number_formats, active_fill,
                                           state_details_sheet=oregon_state_details.SHEET if ordered_oregon else None,
                                           prepared_missouri=retirement_source and not missouri_intake,
                                           missouri_intake=missouri_intake)
            if n == oregon_state_details.SHEET:
                report_layout._columns(root, (12, 15, 25, 16, 16, 16, 45, 2, 2))
                for column in root.find(x('cols'))[7:]:
                    column.set('hidden', '1')
                last = (oregon_state_details.ira_entries(editor)[-1].visible
                        if with_oregon_ira_credit else state_catalog.KANSAS_BASIS_ENTRY
                        if with_kansas_invested_annual else 18 if with_shared_kansas else 15)
                heights = {1: 37, 2: 33, 5: 30, 10: 32}
                continuation = oregon_state_details.continuation_entries(editor)
                if continuation:
                    last = continuation[-1].visible
                    heights[last] = 41
                if missouri_intake:
                    last = 44
                    heights.update({38: 31, 39: 40, 41: 40})
                if kansas_dated_savings:
                    last = kansas_dated_savings_workbook.ENTRY_ROWS[-1]
                    heights.update({30: 31, 34: 40, 38: 40})
                report_layout._rows(root, last, 29, heights)
                scope_rows = ('A6:G6', 'A7:G7') if oregon_hours_only else ()
                if with_oregon_ira_credit or with_shared_kansas:
                    scope_rows += ('A16:G16',)
                if private_oregon_annual:
                    scope_rows += ('A21:G21',)
                if continuation:
                    heading = continuation[0].visible - 1
                    scope_rows += (f'A{heading}:G{heading}',)
                if missouri_intake:
                    scope_rows += ('A38:G38',)
                if kansas_dated_savings:
                    heading = kansas_dated_savings_workbook.HEADING
                    scope_rows += (f'A{heading}:G{heading}',)
                report_layout._merges(root, ['A2:G2', 'A3:C3', 'D3:G3', *scope_rows, 'A10:G10', 'A11:G11'])
                report_layout._link(root, {'A3': f"'{input_order.SHEET}'!A7"})
            if n in (oregon_combined_credit_quote.SHEET, oregon_combined_credit_path.QUOTE):
                report_layout._columns(root, (49, 37, 63))
                report_layout._rows(root, 49, 22, {1: 34, 2: 29, 21: 36, 30: 30})
                data.find(x('row') + '[@r="3"]').set('hidden', '1')
                report_layout._merges(root, ['A1:C1', 'A2:C2', 'A4:C4', 'B5:C5', 'A14:C14', 'A25:C25', 'A32:C32'])
            if n in (oregon_combined_credit_search.SHEET, oregon_combined_credit_path.SEARCH):
                report_layout._columns(root, (46, 35, 66, 2, 2) if n == oregon_combined_credit_path.SEARCH else (46, 35, 66))
                if n == oregon_combined_credit_path.SEARCH:
                    root.find(x('cols'))[4].set('hidden', '1')
                report_layout._rows(root, 21 if oregon_combined_credit_settlement.SHEET in plan['cells'] else 19,
                                    24, {1: 34, 2: 34})
                report_layout._merges(root, ['A1:C1', 'A2:C2', 'A4:C4', 'B5:C5', 'A13:C13'])
            if n in (oregon_combined_credit_settlement.SHEET, oregon_combined_credit_path.SETTLEMENT):
                report_layout._columns(root, (48, 42, 44, 3, 3))
                root.find(x('cols'))[4].set('hidden', '1')
                report_layout._rows(root, 37, 23, {1: 34, 2: 32, 7: 30, 8: 30, 9: 30, 37: 34})
                report_layout._merges(root, ['A1:C1', 'A2:C2', 'A4:C4', 'B5:C5', 'B7:C7', 'B8:C8', 'B9:C9',
                                             'A11:C11', 'A27:C27', 'A37:C37'])
                following = n == oregon_combined_credit_path.SETTLEMENT
                search_sheet = oregon_combined_credit_path.SEARCH if following else oregon_combined_credit_search.SHEET
                quote_sheet = oregon_combined_credit_path.QUOTE if following else oregon_combined_credit_quote.SHEET
                report_layout._link(root, {'A3': f"'{search_sheet}'!B14", 'C3': f"'{quote_sheet}'!B15"})
            if input_order.SHEET in plan['cells']:
                ordered_input_layout.retarget_links(root)
            protection.apply(n, root, oregon_hours_only=oregon_hours_only, with_oregon_ira_credit=with_oregon_ira_credit,
                             with_shared_kansas=with_shared_kansas,
                             with_kansas_invested_annual=with_kansas_invested_annual,
                             bound_oregon_credit=bound_oregon_credit, oregon_ira_editor=editor,
                             with_missouri_brokerage=missouri_intake, with_kansas_dated_savings=kansas_dated_savings)
            workbook_metadata.clear_revision_ids(root)
            changes[part]=pack(root); print(n,len(edits),flush=True)
        changes['xl/styles.xml'] = pack(style_root)
        app = read(src, 'docProps/app.xml')
        private_oregon_trial = risk_schema in (
            state_catalog.ORDERED_SHARED_CREDIT_TRIAL_SCHEMA, state_catalog.ORDERED_SHARED_CREDIT_UPPER_SCHEMA,
        )
        workbook_layout.apply_tab_order(wb, app, private_oregon_trial=private_oregon_trial,
                                        private_oregon_annual=private_oregon_annual and not retirement_source)
        report_layout.install_print_names(wb)
        install_dashboard(src, authored, wb, changes, sp['Summary'], ap['Summary'])
        native_package.install(wb, changes, plan.get('native_names', {}),
                               with_buttons=editor not in (input_order.VERSION, *oregon_state_details.DIAGNOSTIC_VERSIONS))
        # Keep the native conversion charts below the comparison controls.
        part = 'xl/drawings/drawing2.xml'
        drawing = read(src, part)
        decision_layout.conversion_charts(drawing)
        changes[part] = pack(drawing)
        wb.find(x('calcPr')).set('fullCalcOnLoad','1')
        wb.find(x('calcPr')).set('calcMode','auto')
        skip.update(workbook_metadata.clean_metadata(src, wb, app, ct, rel, changes))
        workbook_metadata.compact_shared_strings(src, (part for part in sp.values() if part not in skip), changes)
        changes['docProps/app.xml'] = pack(app)
        changes.update({'xl/workbook.xml':pack(wb),'xl/_rels/workbook.xml.rels':pack(rel),'[Content_Types].xml':pack(ct)})
        for index, title in [(2,'Incremental tax and healthcare cost per dollar converted'),(3,'Current-year tax and healthcare costs')]:
            part=f'xl/charts/chart{index}.xml'; chart=read(src,part)
            for formula in chart.iter(q(C, 'f')):
                sheet, sep, address = (formula.text or '').partition('!')
                if sep and sheet.strip("'") == 'Income_Targeting':
                    rows = {41: FIRST_TRIAL - 1, 42: FIRST_TRIAL, 92: LAST_TRIAL}
                    address = re.sub(r'\$(41|42|92)\b', lambda match: f'${rows[int(match[1])]}', address)
                    formula.text = f"'{CONVERSION_DETAIL}'!{address}"
            title_node=chart.find(f'.//{q(C,"chart")}/{q(C,"title")}')
            if title_node is not None:
                runs=list(title_node.iter(q(A,'t')))
                if runs:
                    runs[0].text=title
                    for run in runs[1:]: run.text=''
            decision_layout.conversion_chart_style(chart)
            changes[part]=pack(chart)
        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as out:
            for p in src.namelist():
                if p not in skip: out.writestr(p,changes.pop(p) if p in changes else src.read(p))
            for p,content in changes.items(): out.writestr(p,content)
    print(target)

if __name__=='__main__': main()

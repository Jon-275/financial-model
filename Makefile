PYTHON ?= python3
WORKBOOK ?= workbook/retirement-model.xlsm
PDF ?= docs/examples/retirement-plan-example.pdf

export PYTHONPATH := tools:tests

.PHONY: check-quick check-calc check-report check-release

check-quick:
	"$(PYTHON)" -m unittest test_docs_and_glossary test_site_release_manifest test_macro_runner_contract

check-calc:
	@calc="$${SOFFICE_BIN:-soffice}"; command -v "$$calc" >/dev/null || { \
		echo "Calc checks require LibreOffice. Set SOFFICE_BIN or put soffice on PATH." >&2; exit 1; \
	}; "$$calc" --version
	"$(PYTHON)" -m unittest test_native_return_precision_formulas test_risk_mfs_workbook test_risk_missouri_worksheet

check-report:
	"$(PYTHON)" tests/example_pdf_acceptance.py "$(WORKBOOK)" "$(PDF)"
	"$(PYTHON)" -m unittest test_prepare_example_pdf

check-release:
	@test "$(WORKBOOK)" = workbook/retirement-model.xlsm && test "$(PDF)" = docs/examples/retirement-plan-example.pdf || { \
		echo "check-release requires the tracked workbook and PDF. Use check-report for a candidate." >&2; exit 1; \
	}
	$(MAKE) check-report
	"$(PYTHON)" tools/check_workbook_commit.py --tracked
	"$(PYTHON)" tests/model_acceptance.py --release "$(WORKBOOK)"
	"$(PYTHON)" tests/six_state_workbook_acceptance.py "$(WORKBOOK)"

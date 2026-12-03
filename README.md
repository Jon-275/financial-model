# Retirement planner

Test whether income and savings can cover spending and taxes through retirement. Compare retirement ages, budgets and market returns.

The model estimates taxes for a single person or a couple filing jointly who live all year in California, Florida or Texas. Joint plans can include selected assumptions for a surviving spouse. The workbook is for educational use and includes fictional examples. [Scope and limits](docs/model-guide.md#items-to-estimate-separately)

**[Download the workbook](https://github.com/Jon-275/financial-model/releases/download/v1.5.0/retirement-model.xlsm)** · **[View the website](https://jon-275.github.io/financial-model/)** · **[Preview the report](https://github.com/Jon-275/financial-model/releases/download/v1.5.0/retirement-plan-example.pdf)**

<a href="https://github.com/Jon-275/financial-model/releases/download/v1.5.0/retirement-plan-example.pdf"><img src="docs/images/summary.png" alt="Fictional retirement report showing the outlook and simulated portfolio balances" width="680"></a>

*Page 1 of the six-page report for a fictional single filer in Texas.*

## Before you start

- Use **desktop Excel for Mac** and keep the `.xlsm` file format. Windows is unverified. [v1.5.0 release notes](https://github.com/Jon-275/financial-model/releases/tag/v1.5.0)
- **Run market risk** needs macros in desktop Excel. You can review the base plan with macros off. Excel for the web can show saved results.
- Keep calculation set to **Automatic**. The base projection updates when you edit inputs.
- Use **100 paired paths** while trying changes or **1,000** for a final report. Runtime depends on your Mac and plan. [Measured runtimes](docs/risk-analysis.md#measured-runtime)

You do not need Python or a copy of the source code. Save a private copy before entering personal figures.

## Learn with the fictional workbook

Start by reading the included plan, then try a one-input comparison. The lessons cover investing early, entering your own figures, and reading and saving the report. [Workbook lessons](docs/README.md#learn-by-doing)

## Test different scenarios

Start with the fictional Single plan. On **Plan Inputs**, choose a scenario number. Under **Household and plan dates**, use the **State tax jurisdiction** dropdown in that scenario's column, then set **Household filing profile** in the same column. To compare retirement age or spending, save the first **Summary**, then change that one input in the same scenario. Run market risk again before comparing market results. [Try the fictional Single plan](docs/getting-started.md)

## Follow the workbook

Follow the tabs from left to right:

| Tab | What to do |
| --- | --- |
| Start Here | Save a copy and open Plan Inputs. |
| Plan Inputs | Select a scenario, choose its state and filing profile, and enter your figures. |
| Summary | Read the six-page report and save it as a PDF. |
| Planning Metrics | Review the supporting figures. |
| Asset_Allocation | Review investment mixes and returns. |
| Income_Targeting | Compare Roth conversions. |
| Risk_Settings | Set up market tests, then run them from Summary. |
| Tax_Tables | Review tax values and their effective years. |
| Appendix | Open the annual schedules and calculation checks. |

[Workbook guide](docs/model-guide.md) · [Input reference](docs/input-reference.md) · [Market risk guide](docs/risk-analysis.md) · [All documentation](docs/README.md)

## Help

[Ask a question or report a problem](https://github.com/Jon-275/financial-model/issues/new/choose). Include your Excel version, steps and exact message. Use fictional figures; do not attach a personal workbook or report.

## Development

For development, see the [build and test guide](tests/README.md) and the [state expansion pilot](docs/development/state-expansion-plan.md#published-workbook-and-pilot). [Tax data review](docs/annual-tax-review.md) · [Website and release maintenance](docs/publishing.md) · [Releases](https://github.com/Jon-275/financial-model/releases)

The [shared plan contract](contracts/README.md) documents the allocation handoff and fictional parity fixtures.

The original workbook, source code and documentation use the [Apache 2.0 license](LICENSE).

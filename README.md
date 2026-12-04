# Retirement planner

Test whether income and savings can cover spending and taxes through retirement. Compare retirement ages, budgets and market returns.

The model estimates taxes for supported Single and Joint plans for full-year residents of California, Florida, Texas, Kansas and Oregon. Joint plans can include selected assumptions for a surviving spouse. Missouri has two prepared market examples, one Single and one Joint. The workbook is for educational use and includes fictional examples. [Scope and limits](docs/model-guide.md#items-to-estimate-separately)

**[Download the workbook](https://github.com/Jon-275/financial-model/releases/download/v1.6.0/retirement-model.xlsm)** · **[View the website](https://jon-275.github.io/financial-model/)** · **[Preview the report](https://github.com/Jon-275/financial-model/releases/download/v1.6.0/retirement-plan-example.pdf)**

<a href="https://github.com/Jon-275/financial-model/releases/download/v1.6.0/retirement-plan-example.pdf"><img src="docs/images/summary.png" alt="Fictional retirement report showing the outlook and simulated portfolio balances" width="680"></a>

*Page 1 of the six-page report for a fictional single filer in Texas.*

## Before you start

Use **desktop Excel for Mac** and save a private copy in `.xlsm` format. Keep calculation set to **Automatic**. Enable macros if you want to run market risk. Windows is unverified. [Release notes](https://github.com/Jon-275/financial-model/releases/tag/v1.6.0)

## Learn with the fictional workbook

Start by reading the included plan, then try a one-input comparison. The lessons cover investing early, entering your own figures, and reading and saving the report. [Workbook lessons](docs/README.md#learn-by-doing)

<a id="test-different-scenarios"></a>

## Test one change

Open **Texas Single example** and save the first **Summary**. Change one input, such as retirement age, and compare the new result. [Try the example](docs/getting-started.md)

## Follow the workbook

Start with **Start Here**, edit **Plan Inputs** and use **State Details** if you select Kansas or Oregon. Read the results on **Summary**. [Find help for each tab](docs/README.md#follow-the-workbook)

## Help

[Ask a question or report a problem](https://github.com/Jon-275/financial-model/issues/new/choose). Include your Excel version, steps and exact message. Use fictional figures and keep your personal workbook private.

## Development

For development, see the [build and test guide](tests/README.md) and the [state expansion pilot](docs/development/state-expansion-plan.md#published-workbook-and-pilot). [Tax data review](docs/annual-tax-review.md) · [Website and release maintenance](docs/publishing.md) · [Releases](https://github.com/Jon-275/financial-model/releases)

The [shared plan contract](contracts/README.md) documents the allocation handoff and fictional parity fixtures.

The original workbook, source code and documentation use the [Apache 2.0 license](LICENSE).

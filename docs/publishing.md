# Website and releases

For maintainers. [Documentation index](README.md) · [Workbook checks](../tests/README.md)

## Website

The [public website](https://jon-275.github.io/financial-model/) uses plain HTML and CSS in `site/`. It has no JavaScript, external fonts or analytics. It links to the workbook guides and packages the approved workbook, example PDF and license as downloads.

Use Python 3.11 or later to build and preview the site locally.

```sh
python3 tools/build_site.py
python3 -m http.server 8000 --directory scratch/site
```

Open `http://localhost:8000`. The builder checks local file links and same-page anchors. It verifies downloads and report previews against the [public release manifest](../site/release-manifest.json) before packaging and again on the packaged files. The build publishes the manifest and a matching `SHA256SUMS.txt` in `downloads/`. The checksums are sorted by filename and use the same format as the GitHub release.

In `site/index.html`, use a quoted GitHub link under `/blob/main/docs/` for each public product guide. The builder pins these links in the generated site to the manifest's `guides_revision` and preserves their page anchors. It also fills in the version label and release notes link from the manifest. For a guide correction on an existing release, point `guides_revision` at the reviewed documentation commit. Keep the release source commit and artifact digests tied to the released files.

Verify the packaged downloads locally:

```sh
(cd scratch/site/downloads && shasum -a 256 -c SHA256SUMS.txt)
```

The build is a check of the published bytes. Use the [workbook checks](../tests/README.md) to validate calculations and Excel behavior. Keep personal files outside the generated site directory, which the builder replaces.

The **Website** workflow builds pull requests and deploys from `main`. In **Settings → Pages**, keep **GitHub Actions** as the source. Keep the public URL in the repository's About section.

## Report previews

The images in `docs/images/` show pages 1, 3 and 5 of the fictional example PDF. After updating the PDF, regenerate them:

```sh
pdftoppm -f 1 -l 1 -scale-to 1500 -singlefile -png docs/examples/retirement-plan-example.pdf docs/images/summary
pdftoppm -f 3 -l 3 -scale-to 1500 -singlefile -png docs/examples/retirement-plan-example.pdf docs/images/market-risk
pdftoppm -f 5 -l 5 -scale-to 1500 -singlefile -png docs/examples/retirement-plan-example.pdf docs/images/input-decisions
```

Inspect each image. Use fictional figures and label report pages clearly; they are not screenshots of editable inputs.

`docs/images/social-preview.png` is the website's link-preview image. Upload the same image in **Settings → General → Social preview** for the repository.

## Workbook releases

1. Complete the [workbook release checks](../tests/README.md#share-an-updated-workbook), including native Excel checks as needed. A documentation change does not establish new workbook validation.
2. Choose the reviewed artifact source commit and a version tag. Use a patch version for corrections, a minor version for compatible features and a major version for incompatible changes. The manifest identifies the commit that supplies the release bytes. If those bytes change in the activation PR, put them in an earlier commit so the manifest can point to that commit.
3. Update `site/release-manifest.json` with the approved version, artifact source commit, guide commit, file digests and platform evidence. Use the exact tested Mac build and the recorded reconciliation counts. Keep the public guide and site claims within the recorded scope.
4. Run [release qualification](#qualify-the-reviewed-release-source) on that source. Record the passing run, tested tree and artifact hashes with the native Mac evidence.
5. Review the draft GitHub release for that exact commit. Attach `retirement-model.xlsm`, `retirement-plan-example.pdf`, `LICENSE.txt` and `SHA256SUMS.txt` from the reviewed site build. Record changes, limits, checks performed, Excel version and checks still open.
6. Publish the reviewed release and verify that its tag resolves to the manifest's source commit. Download the files from the versioned release and verify their checksums and the checksum file against the reviewed site build. Repeat the qualification receipt check from the activation worktree, then activate the version on Pages through the reviewed PR.
7. After Pages deploys, download the public files from both channels into separate directories and verify each with its checksum file. Compare both checksum files to the reviewed build. Compare the Pages previews with the manifest and smoke-test the download and guide links from the live site.

For a release that changes filing or state support, check the exact candidate against the reviewed design. Verify the same ordinary household inputs across the state or filing choices that the release claims to support. Include input changes, failures, and state-specific tax thresholds. Base the README, guide, site and release note claims on the combinations that were independently verified. Confirm that the workbook and tagged PDF show the same opening filing status and state as the public example. Use the relevant Mac print outputs to check captions, page breaks and values. Keep the example figures and previews tied to the exact release workbook and PDF.

### Qualify the reviewed release source

From the release worktree, set `source_sha` to the manifest's full source
commit. Start the run from protected `main` when the full workbook slot is
free. Use the [Actions run](https://github.com/Jon-275/financial-model/actions/workflows/workbook-checks.yml)
for that dispatch to set `run_id`. Wait for the **Release workbook
qualification** result, then verify the receipt and local files.

```sh
gh workflow run workbook-checks.yml --repo Jon-275/financial-model --ref main -f source_sha="$source_sha"
gh run watch "$run_id" --repo Jon-275/financial-model --exit-status
python3 tools/workbook_ci_receipt.py "$run_id" --release
```

The run summary shows the tested commit and tree, which can differ from
the workflow commit displayed by GitHub. The receipt check requires the
successful full release run and matches its commit, tree and download
hashes to the manifest and local files. Keep the run and attempt number
with the release evidence. A guide-only revision of an existing version
keeps that version's original artifact evidence.

Run the publication smoke check from the same worktree as the reviewed site build. It uses `curl` to compare the versioned release downloads with the staged files. Add `--pages` after deployment to compare the published HTML, styles, release metadata, downloads and previews. Open the live guide links separately to confirm the pinned pages and headings.

```sh
python3 tools/check_public_release.py
python3 tools/check_public_release.py --pages
```

If activation needs to be reversed, restore the last verified manifest, matching artifacts, preview images and public guide links through a PR. Keep the original release tag and checksum record intact. Publish corrected files under a new version.

## Repository details

Keep the description, website link and topics current. Current topics include `retirement-planning`, `financial-modeling`, `excel`, `vba`, `python`, `scenario-analysis` and `personal-finance`.

Use fictional figures in issues, screenshots and shared workbooks. Check the README, first-use guide and site for matching requirements and limits before each release.

// Run against a staged Pages site or a public HTTPS deployment.
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {resolve} from "node:path";

const [origin, dependencyDirectory, executablePath] = process.argv.slice(2);
const require = createRequire(resolve(dependencyDirectory, "package.json"));
const {chromium} = require("playwright");
const {AxeBuilder} = require("@axe-core/playwright");
const browser = await chromium.launch({executablePath});

try {
  for (const viewport of [{width: 1440, height: 900}, {width: 390, height: 844}]) {
    const context = await browser.newContext({viewport});
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const navigate = async (path) => {
      const response = await page.goto(new URL(path, origin).href);
      assert.equal(response.status(), 200);
    };
    const accessibility = async () => {
      const results = await new AxeBuilder({page}).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
      assert.deepEqual(results.violations.map(({id, nodes}) => ({id, nodes: nodes.map((node) => node.target)})), []);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    };
    await navigate("./");
    await page.getByRole("heading", {name: "Documentation for the version you use"}).waitFor();
    await accessibility();
    await page.getByRole("navigation", {name: "Main"}).getByText("Documentation").click();
    await page.getByLabel("Filter guides").fill("performance");
    await page.getByRole("status").getByText("1 guide", {exact: true}).waitFor();
    await accessibility();
    await page.getByRole("link", {name: "Supported Libraries"}).click();
    const library = page.getByLabel("Filter by library or version");
    await library.fill("pydantic");
    await page.getByRole("status").getByText("1 library", {exact: true}).waitFor();
    await page.locator("summary").filter({hasText: "2.7.4"}).click();
    assert.match(await page.getByRole("link", {name: "docs/migration.md"}).getAttribute("href"), /1ab655a/);
    await accessibility();
    await navigate("demo/#upgrade");
    await page.getByRole("heading", {name: "Recorded dependency upgrade"}).waitFor();
    const search = page.getByRole("searchbox", {name: "Search documentation"});
    const submit = page.getByRole("button", {name: "Search", exact: true});
    const first = page.locator("#search-output summary").first();
    await first.waitFor();
    const initial = await first.textContent();
    await search.fill("BasicAuth");
    await submit.click();
    await first.waitFor();
    assert.notEqual(await first.textContent(), initial);
    assert.match(await page.locator("#search-output details[open] a").getAttribute("href"), /26d48e0/);
    await page.getByLabel("Exact version").fill("0.27.2");
    await submit.click();
    assert.match(await page.locator("#search-output details[open] a").getAttribute("href"), /609df7e/);
    await search.fill("uniquelynotfoundoctopus");
    await submit.click();
    await page.getByText("No matching passages in this snapshot.").waitFor();
    await page.getByLabel("Exact version").fill("99.0");
    await submit.click();
    await page.getByText(/Version unavailable for httpx/).waitFor();
    assert.equal(await first.count(), 0);
    await page.getByLabel("Library", {exact: true}).selectOption("flask");
    await first.waitFor();
    assert.match(await page.locator("#search-output details[open] a").getAttribute("href"), /pallets\/flask\/blob\/c12a5d8/);
    await page.getByLabel("Example call").selectOption("Legacy proxy mapping");
    await page.locator("#call-output").getByText("breaking", {exact: true}).waitFor();
    await page.getByLabel("Symbol", {exact: true}).selectOption("httpx.AsyncClient");
    await page.getByLabel("From HTTPX").selectOption("0.28.1");
    assert.equal(await page.getByLabel("Symbol", {exact: true}).isDisabled(), true);
    await page.getByLabel("To HTTPX").selectOption("0.27.2");
    assert.equal(await page.getByLabel("Symbol", {exact: true}).isEnabled(), true);
    await accessibility();
    assert.deepEqual(errors, []);
    await context.close();
    console.log(`${viewport.width}×${viewport.height}: search, sources, upgrade, navigation and axe checks passed`);
  }
} finally {
  await browser.close();
}

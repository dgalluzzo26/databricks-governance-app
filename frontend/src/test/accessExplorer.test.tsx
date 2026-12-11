import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { fakeServices, renderApp, testTableAccessInsight } from "./renderApp";

describe("Access explorer", () => {
  it("analyzes a table and shows masks, row filter, and suggestions", async () => {
    const user = userEvent.setup();
    const services = fakeServices();
    const analyze = vi.spyOn(services.accessExplorer, "analyze");
    renderApp("/access-explorer", services);

    expect(await screen.findByRole("heading", { name: "Access explorer" })).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText("catalog.schema.table"), "demo.default.customers");
    await user.click(screen.getByRole("button", { name: "Analyze" }));

    expect(analyze).toHaveBeenCalledWith({
      fullName: "demo.default.customers",
      tableFullName: "demo.default.customers",
    });
    expect(await screen.findByText("demo.default.customers")).toBeInTheDocument();

    const sensitivity = screen.getByRole("table", { name: "Sensitivity suggestions" });
    expect(within(sensitivity).getAllByText("finance.budget.PII.Name").length).toBeGreaterThan(0);
    expect(
      within(sensitivity).getByRole("checkbox", {
        name: "Select sensitivity=finance.budget.PII.Name",
      }),
    ).toBeChecked();
    const dataAccess = screen.getByRole("table", { name: "Data access suggestions" });
    expect(within(dataAccess).getByText("Already held")).toBeInTheDocument();
    expect(within(dataAccess).queryByText("Not requestable yet")).not.toBeInTheDocument();
    expect(within(sensitivity).queryByRole("combobox")).not.toBeInTheDocument();
    expect(within(sensitivity).getByText("finance.budget.PII.Name")).toBeInTheDocument();
    expect(within(sensitivity).queryByText("broader path")).not.toBeInTheDocument();

    const wildcard = screen.getByRole("table", { name: "Row filter wildcard" });
    expect(
      within(wildcard).getByRole("checkbox", {
        name: "Select state=*",
      }),
    ).toBeChecked();
    // Concrete values stay hidden until the user searches.
    expect(screen.queryByRole("checkbox", { name: "Select state=CA" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Request \d+ selected$|^Request$/ })).toBeDisabled();
    expect(screen.getByRole("link", { name: "My requests" })).toHaveAttribute(
      "href",
      "/identity?tab=my-requests",
    );

    const create = vi.spyOn(services.identityAttributes, "createAccessRequest");
    const expiry = screen.getByLabelText("Requested expiry");
    await user.clear(expiry);
    await user.type(expiry, "2030-01-15T12:00");
    await user.click(screen.getByRole("button", { name: /^Request \d+ selected$|^Request$/ }));
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({
        attributeKey: "sensitivity",
        attributeValue: "finance.budget.PII.Name",
      }),
    );
    expect(create).toHaveBeenCalledWith(
      expect.objectContaining({
        attributeKey: "state",
        attributeValue: "*",
      }),
    );

    const columns = screen.getByRole("table", { name: "Column access" });
    expect(within(columns).getByText("Masked")).toBeInTheDocument();
    expect(within(columns).getByText("Not governed")).toBeInTheDocument();
    expect(screen.getByText("No rows")).toBeInTheDocument();
  });

  it("searches tables and analyzes a hit", async () => {
    const user = userEvent.setup();
    const services = fakeServices();
    const search = vi.spyOn(services.accessExplorer, "search");
    const analyze = vi.spyOn(services.accessExplorer, "analyze");
    renderApp("/access-explorer", services);

    expect(await screen.findByRole("heading", { name: "Access explorer" })).toBeInTheDocument();
    await user.type(
      await screen.findByPlaceholderText("Type at least 2 characters"),
      "cust",
    );
    expect(await screen.findByRole("table", { name: "Table search results" })).toBeInTheDocument();
    expect(search).toHaveBeenCalled();
    const results = screen.getByRole("table", { name: "Table search results" });
    await user.click(within(results).getAllByRole("button", { name: "Analyze" })[0]!);
    expect(analyze).toHaveBeenCalledWith({
      fullName: "demo.default.customers",
      tableFullName: "demo.default.customers",
    });
  });

  it("browses the tree lazily: catalog, then schema, then table click analyzes", async () => {
    const user = userEvent.setup();
    const services = fakeServices();
    const schemas = vi.spyOn(services.accessExplorer, "schemas");
    const tables = vi.spyOn(services.accessExplorer, "tables");
    const analyze = vi.spyOn(services.accessExplorer, "analyze");
    renderApp("/access-explorer", services);

    expect(schemas).not.toHaveBeenCalled();
    await user.click(await screen.findByRole("treeitem", { name: /demo$/ }));
    expect(schemas).toHaveBeenCalledWith("demo", expect.anything());

    await user.click(await screen.findByRole("treeitem", { name: /default$/ }));
    expect(tables).toHaveBeenCalledWith("demo", "default", expect.anything());

    await user.click(await screen.findByRole("treeitem", { name: /customers/ }));
    expect(analyze).toHaveBeenCalledWith({
      fullName: "demo.default.customers",
      tableFullName: "demo.default.customers",
    });
  });
});

describe("Access explorer row-filter selection", () => {
  it("searches values, selects matches, and clears without listing every value", async () => {
    const user = userEvent.setup();
    const services = fakeServices();
    renderApp("/access-explorer", services);

    await user.type(await screen.findByPlaceholderText("catalog.schema.table"), "demo.default.customers");
    await user.click(screen.getByRole("button", { name: "Analyze" }));

    const wildcard = await screen.findByRole("table", { name: "Row filter wildcard" });
    const star = within(wildcard).getByRole("checkbox", { name: "Select state=*" });
    expect(star).toBeChecked();

    await user.type(screen.getByLabelText("Find row-filter values"), "CA");
    const matches = await screen.findByRole("table", { name: "Row filter value matches" });
    const ca = within(matches).getByRole("checkbox", { name: "Select state=CA" });
    expect(ca).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "Select matches (1)" }));
    expect(ca).toBeChecked();
    expect(star).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Remove state=CA" })).toBeInTheDocument();

    await user.click(star);
    expect(star).toBeChecked();
    expect(ca).not.toBeChecked();

    await user.click(screen.getByRole("button", { name: "Clear all row-filter values" }));
    expect(star).not.toBeChecked();
  });
});

describe("Access explorer views", () => {
  it("shows the object type and every row-filter dimension a view inherits", async () => {
    const user = userEvent.setup();
    const services = fakeServices();
    const base = testTableAccessInsight;
    vi.spyOn(services.accessExplorer, "analyze").mockResolvedValue({
      ...base,
      tableType: "VIEW",
      rowFilters: [
        { ...base.rowFilter, dimensionKey: "state", columnName: "state" },
        {
          ...base.rowFilter,
          dimensionKey: "region",
          columnName: "region",
          notes: "Inherited from demo.default.src_regions.region",
        },
      ],
    });
    renderApp("/access-explorer", services);

    await user.type(await screen.findByPlaceholderText("catalog.schema.table"), "demo.default.v_people");
    await user.click(screen.getByRole("button", { name: "Analyze" }));

    expect(await screen.findByText("Row filters (2)")).toBeInTheDocument();
    expect(screen.getByText("VIEW")).toBeInTheDocument();
    expect(screen.getAllByText("region").length).toBeGreaterThan(0);
    expect(screen.getByText("Inherited from demo.default.src_regions.region")).toBeInTheDocument();
  });

  it("lets users browse available subscriptions in Access Explorer and submit a join request", async () => {
    const user = userEvent.setup();
    const services = fakeServices();
    vi.spyOn(services.subscriptions, "catalog").mockResolvedValue({
      total: 1,
      items: [
        {
          subscriptionId: "sub-ent",
          name: "enterprise_tables",
          displayName: "Enterprise Reference Data",
          description: "Broadly shareable summary tables",
          phase: "ACTIVE",
          startsAt: "2026-01-01T00:00:00Z",
          expiresAt: "2027-01-01T00:00:00Z",
          resources: [
            {
              selector: "TAG_MATCH",
              securableKind: null,
              fullName: null,
              label: null,
              conditions: [{ tagKey: "access_level", values: ["enterprise"], match: "EXACT" }],
              levels: ["TABLE"],
              preset: "READ",
              privileges: [],
            },
          ],
          attributes: [],
          matchedObjects: ["dga_incidents.declarations.summary"],
          approvers: [{ principalName: "data-steward@example.com", principalType: "USER" }],
          routedTo: "category_approvers",
          isMember: false,
          pendingRequestId: null,
        },
      ],
    });
    const requestJoin = vi.spyOn(services.subscriptions, "requestJoin");
    renderApp("/access-explorer", services);

    await user.click(await screen.findByRole("tab", { name: /Subscriptions \(1\)/ }));
    expect(await screen.findByText("Enterprise Reference Data")).toBeInTheDocument();
    expect(screen.getByText(/data-steward@example\.com/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Request access" }));
    await user.type(screen.getByPlaceholderText(/Why you need access/), "Need enterprise summary tables");
    await user.click(screen.getByRole("button", { name: "Submit request" }));

    expect(requestJoin).toHaveBeenCalledWith("sub-ent", "Need enterprise summary tables");
  });
});

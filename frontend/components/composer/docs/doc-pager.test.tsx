import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Breadcrumbs } from "./breadcrumbs";
import { DocPager } from "./doc-pager";

afterEach(cleanup);

describe("DocPager", () => {
  it("links to the previous and next pages", () => {
    render(
      <DocPager
        prev={{ slug: "manuals/getting-started", title: "Getting started" }}
        next={{ slug: "manuals/admin-guide", title: "Admin guide" }}
      />
    );
    expect(screen.getByRole("link", { name: /Previous.*Getting started/ })).toHaveAttribute(
      "href",
      "/docs/manuals/getting-started"
    );
    expect(screen.getByRole("link", { name: /Next.*Admin guide/ })).toHaveAttribute(
      "href",
      "/docs/manuals/admin-guide"
    );
  });

  it("omits a missing neighbour", () => {
    render(<DocPager prev={null} next={{ slug: "a/b", title: "B" }} />);
    expect(screen.queryByText("Previous")).toBeNull();
    expect(screen.getByRole("link", { name: /Next.*B/ })).toBeInTheDocument();
  });

  it("renders nothing with no neighbours", () => {
    const { container } = render(<DocPager />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("Breadcrumbs", () => {
  it("shows Documents > Section > Page with the last crumb as the current page", () => {
    render(
      <Breadcrumbs
        items={[
          { label: "Documents", href: "/docs" },
          { label: "User manuals", href: "/docs/manuals/getting-started" },
          { label: "Designer guide" },
        ]}
      />
    );
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Documents" })).toHaveAttribute("href", "/docs");
    expect(screen.getByRole("link", { name: "User manuals" })).toBeInTheDocument();
    expect(screen.getByText("Designer guide")).toHaveAttribute("aria-current", "page");
    expect(screen.queryByRole("link", { name: "Designer guide" })).toBeNull();
  });
});

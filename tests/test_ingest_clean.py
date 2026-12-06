from kiwi_ask.ingest.clean import PAGE_BREAK, clean


def test_removes_printed_urls_in_parentheses() -> None:
    md = "Read the rules (https://www.tenancy.govt.nz/rent/) before you start.\n"
    assert clean(md) == "Read the rules before you start.\n"


def test_removes_printed_url_that_wraps_onto_the_next_line() -> None:
    md = "See the form (https://www.tenancy.govt.nz/assets/forms-\ntemplates/a.pdf) here.\n"
    assert clean(md) == "See the form here.\n"


def test_removes_printed_url_with_ocr_space_in_scheme() -> None:
    # Real Document Intelligence output: "https://" comes back as "https:/ /".
    md = (
        "Pet-related damage (https:/ /www.tenancy.govt.nz/maintenance-and-\n"
        "inspections/damage/) is covered.\n"
    )
    assert clean(md) == "Pet-related damage is covered.\n"


def test_keeps_website_mentions_in_body_text() -> None:
    md = "Visit: www.naturalhazards.govt.nz for more.\n"
    assert clean(md) == md


def test_keeps_ordinary_parentheses_and_link_text() -> None:
    md = "A bond (up to 4 weeks' rent) is [lodged](https://tenancy.govt.nz/bond).\n"
    assert clean(md) == "A bond (up to 4 weeks' rent) is lodged.\n"


def test_removes_tagged_headers_footers_and_page_numbers() -> None:
    md = (
        '<!-- PageHeader="23/11/2026, 10:15 Increasing rent" -->\n'
        "Body text.\n"
        '<!-- PageFooter="https://tenancy.govt.nz/rent" -->\n'
        '<!-- PageNumber="1/3" -->\n'
    )
    assert clean(md) == "Body text.\n"


def test_removes_untagged_browser_print_header_and_footer() -> None:
    md = (
        "23/11/2026, 10:15 Increasing rent » Tenancy Services\n"
        "Body text.\n"
        "https://www.tenancy.govt.nz/rent-bond-and-bills/rent/ 1/3\n"
    )
    assert clean(md) == "Body text.\n"


def test_removes_lines_repeated_on_most_pages() -> None:
    pages = [
        f"Tenancy Services | Te Tāhū o te Ture\n\nContent of page {i}.\n"
        for i in range(4)
    ]
    cleaned = clean(f"\n{PAGE_BREAK}\n".join(pages))
    assert "Te Tāhū" not in cleaned
    assert all(f"Content of page {i}." in cleaned for i in range(4))


def test_single_page_document_keeps_repeated_lines() -> None:
    md = "Call 0800 836 262.\n\nRule one.\n\nCall 0800 836 262.\n"
    assert clean(md) == md


def test_two_page_document_keeps_lines_on_both_pages() -> None:
    md = f"Call 0800 836 262.\n\nPage one.\n{PAGE_BREAK}\nCall 0800 836 262.\n"
    assert clean(md).count("Call 0800 836 262.") == 2


def test_long_line_repeated_on_every_page_is_kept() -> None:
    disclaimer = (
        "This guide is general information only and does not replace the "
        "Residential Tenancies Act 1986."
    )
    pages = [f"{disclaimer}\n\nContent of page {i}.\n" for i in range(4)]
    cleaned = clean(f"\n{PAGE_BREAK}\n".join(pages))
    assert cleaned.count(disclaimer) == 4


def test_keeps_page_breaks_for_page_numbers() -> None:
    assert PAGE_BREAK in clean(f"Page one.\n{PAGE_BREAK}\nPage two.\n")


def test_removes_navigation_lines() -> None:
    md = "Skip to main content\nHome > Rent, bond and bills > Rent\n# Rent\nBody.\n"
    assert clean(md) == "# Rent\nBody.\n"


def test_removes_in_this_section_list_but_keeps_what_follows() -> None:
    md = (
        "# Bond\n\n"
        "## In this section\n\n"
        "- Charging a bond\n"
        "- Refunding a bond\n\n"
        "## Lodging the bond\n\n"
        "- The landlord must lodge it within 23 working days.\n"
    )
    cleaned = clean(md)
    assert "In this section" not in cleaned
    assert "Charging a bond" not in cleaned
    assert "## Lodging the bond" in cleaned
    assert "- The landlord must lodge it within 23 working days." in cleaned


def test_bold_in_this_section_heading_is_also_removed() -> None:
    md = "Intro.\n\n**In this section**\n- Link one\n- Link two\n\nMore text.\n"
    assert clean(md) == "Intro.\n\nMore text.\n"


def test_removes_site_logo_heading_only() -> None:
    md = "# Tenancy Services\n\n## Rent increases\n\nBody.\n\n## Tenancy Services contacts\n"
    assert clean(md) == "## Rent increases\n\nBody.\n\n## Tenancy Services contacts\n"

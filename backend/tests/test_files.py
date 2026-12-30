# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files in projects. The sample files are made up and built here, byte by byte."""

import base64
import io
import zipfile
from urllib.parse import quote

import httpx2
import pytest

from tests.engine import (
    Delta,
    Refused,
    Script,
    call,
    change,
    messages,
    new_chat,
    talk,
)
from tests.engine import ask as piece

OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def word(*paragraphs: str) -> bytes:
    """The smallest Word file there can be."""
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    package = "http://schemas.openxmlformats.org/package/2006"
    main = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as parts:
        parts.writestr(
            "[Content_Types].xml",
            f'<Types xmlns="{package}/content-types"><Default Extension="rels" ContentType='
            '"application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{WORD}"/></Types>',
        )
        parts.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{package}/relationships"><Relationship Id="a" '
            f'Type="{OFFICE}" Target="word/document.xml"/></Relationships>',
        )
        parts.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{main}"><w:body>{body}</w:body></w:document>',
        )
    return file.getvalue()


@pytest.fixture
def project(client: httpx2.Client) -> str:
    return client.post("/api/projects", json={"name": "Home"}).json()["id"]


def put(client: httpx2.Client, project: str, name: str, data: bytes) -> httpx2.Response:
    url = f"/api/projects/{project}/files"
    return client.post(url, content=data, headers={"X-File-Name": quote(name)})


def ask(project: str, content: str = "Look") -> list[dict[str, object]]:
    chat = new_chat(project_id=project)
    talk(content, chat=chat)
    return messages(chat)[-1]["steps"]


def test_files_are_added_listed_replaced_and_removed(client: httpx2.Client, project: str) -> None:
    added = put(client, project, "Été 2027.docx", word("The roof costs $14,800."))
    assert added.status_code == 201 and added.json()["name"] == "Été 2027.docx"
    put(client, project, "a list.csv", b"Bank,Rate\nBirch,4.29\n")
    again = put(client, project, "a list.csv", b"Bank,Rate\nMaple,4.39\n").json()
    url = f"/api/projects/{project}/files"
    assert [f["name"] for f in client.get(url).json()] == ["a list.csv", "Été 2027.docx"]
    assert client.delete(f"{url}/{again['id']}").status_code == 204
    assert client.delete(f"{url}/{again['id']}").status_code == 404
    assert client.delete(f"/api/projects/other/files/{added.json()['id']}").status_code == 404
    assert put(client, "none", "a.txt", b"Hi").status_code == 404
    client.delete(f"/api/projects/{project}")
    assert client.get(url).json() == []


@pytest.mark.parametrize(
    ("name", "data", "said"),
    [
        ("photo.png", b"\x89PNG\r\n\x1a\n\0\0\0", "PDF, Word, Excel"),
        ("broken.pdf", b"%PDF-1.4 nothing", "damaged"),
        ("empty.txt", b"  \n", "no text"),
        ("", b"Hi", "needs a name"),
    ],
)
def test_a_file_that_cannot_be_read_is_refused(
    client: httpx2.Client, project: str, name: str, data: bytes, said: str
) -> None:
    answer = put(client, project, name, data)
    assert answer.status_code == 422 and said in answer.json()["detail"]
    assert client.get(f"/api/projects/{project}/files").json() == []


def pdf(*pages: str) -> bytes:
    """A PDF with these lines on its pages. A page without any is a picture."""
    drawn = [
        "BT /F 12 Tf " + " ".join(
            f"1 0 0 1 72 {720 - 20 * n} Tm ({line}) Tj" for n, line in enumerate(page.split("\n"))
        ) + " ET" if page else "q 612 0 0 792 0 0 cm /I Do Q"
        for page in pages
    ]  # fmt: skip
    kids = " ".join(f"{5 + 2 * n} 0 R" for n in range(len(pages)))
    dots = b"\x80" * 64 * 64
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /XObject /Subtype /Image /Width 64 /Height 64 /ColorSpace /DeviceGray "
        b"/BitsPerComponent 8 /Length 4096 >>\nstream\n" + dots + b"\nendstream",
    ]
    for n, draw in enumerate(drawn):
        uses = "/Font << /F 3 0 R >>" if pages[n] else "/XObject << /I 4 0 R >>"
        objects += [
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {6 + 2 * n} 0 R "
            f"/Resources << {uses} >> >>".encode(),
            f"<< /Length {len(draw)} >>\nstream\n{draw}\nendstream".encode(),
        ]
    file, places = b"%PDF-1.4\n", list[int]()
    for number, body in enumerate(objects, 1):
        places.append(len(file))
        file += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    table = "".join(f"{place:010} 00000 n \n" for place in places)
    return (
        file
        + (
            f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}"
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(file)}\n%%EOF\n"
        ).encode()
    )


def read(name: str, data: bytes) -> str:
    return piece("file", name, base64.b64encode(data).decode())[1]


def test_a_pdf_is_read_and_a_scan_is_refused() -> None:
    text = "The lease runs for twelve months.\nThe rent is $950.00 a month."
    assert "The rent is $950.00 a month." in read("lease.pdf", pdf(text))
    with pytest.raises(Refused, match="It is a scan"):
        read("lease.pdf", pdf("", ""))
    with pytest.raises(Refused, match="scans or pictures: 2"):
        read("lease.pdf", pdf(text, ""))


def test_a_file_that_is_too_large_is_refused(client: httpx2.Client, project: str) -> None:
    answer = put(client, project, "big.txt", b"a" * (100 * 1024 * 1024 + 1))
    assert answer.status_code == 413 and "100 MB" in answer.json()["detail"]
    assert client.get(f"/api/projects/{project}/files").json() == []


def test_names_and_plain_text() -> None:
    def tidy(name: str) -> str:
        return piece("file", name, base64.b64encode(b"Hi").decode())[0]

    assert tidy("C:\\Users\\me\\my\n  lease.txt") == "my lease.txt"
    assert tidy("../../etc/passwd") == "passwd"
    assert read("a.txt", "Prix : 5 €".encode("utf-16")) == "Prix : 5 €"
    assert read("a.md", b"\xef\xbb\xbf# Hi") == "# Hi"


def test_a_chat_reads_and_searches_the_files_of_its_project(
    client: httpx2.Client, script: Script, project: str
) -> None:
    clauses = "\n".join(f"Clause {n}. The ordinary terms apply here." for n in range(3000))
    put(client, project, "Offer.txt", f"{clauses}\nYou may prepay 15% a year.".encode())
    put(client, project, "Report.docx", word("The roof costs $14,800. See https://roof.example/a."))
    seen = script(
        [
            [*call("search_files", words="prepayment prepay limit")],
            [*call("read_file", file="report.docx")],
            [*call("read_file", file="Offer.txt", part=2)],
            [*call("read_file", file="Lease.pdf")],
            [Delta(content="15%, says Offer.txt.")],
        ]
    )
    steps = ask(project)
    told = str(seen[0].messages[0]["content"])
    assert "The space's files: Offer.txt, Report.docx." in told
    assert "in a search" not in told  # the web is off
    results = [str(step["result"]) for step in steps]
    assert "You may prepay 15% a year." in results[0].split("---")[0]
    assert results[0].startswith("Offer.txt, part ") and "part 1:" not in results[0].split("\n")[0]
    assert "The roof costs $14,800." in results[1]
    assert results[2].startswith("Offer.txt, part 2 of ") and "Clause 0." not in results[2]
    assert not steps[3]["ok"] and "There are: Offer.txt, Report.docx" in results[3]


def test_only_chats_of_a_project_with_files_can_read_them(
    client: httpx2.Client, script: Script, project: str
) -> None:
    seen = script([[Delta(content="Hi")]] * 3)
    ask(project)
    put(client, project, "a.txt", b"Hello")
    change(web_search=True)
    ask(project)
    talk("Look", mode="chat")
    offered = [{tool["function"]["name"] for tool in request.tools} for request in seen]
    assert ["read_file" in names for names in offered] == [False, True, False]
    assert "Never put a name, an address, an amount" in str(seen[1].messages[0]["content"])
    assert {"search_files", "read_file"} <= offered[1]

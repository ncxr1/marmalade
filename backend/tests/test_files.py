# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files in projects. The sample files are made up and built here, byte by byte."""

import io
import subprocess
import zipfile
from urllib.parse import quote

import anydoc
import httpx2
import pytest
from fastapi.testclient import TestClient

from marmalade import files, projects, settings, tools
from marmalade.wire import Delta
from tests.conftest import Script
from tests.test_finance import call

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
def project(client: TestClient) -> str:
    return client.post("/api/projects", json={"name": "Home"}).json()["id"]


def put(client: TestClient, project: str, name: str, data: bytes) -> httpx2.Response:
    url = f"/api/projects/{project}/files"
    return client.post(url, content=data, headers={"X-File-Name": quote(name)})


def ask(client: TestClient, project: str, content: str = "Look") -> list[dict[str, object]]:
    chat = client.post("/api/conversations", json={"project_id": project}).json()["id"]
    client.post(f"/api/conversations/{chat}/messages", json={"content": content})
    return client.get(f"/api/conversations/{chat}").json()["messages"][-1]["steps"]


def test_files_are_added_listed_replaced_and_removed(client: TestClient, project: str) -> None:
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
    client: TestClient, project: str, name: str, data: bytes, said: str
) -> None:
    answer = put(client, project, name, data)
    assert answer.status_code == 422 and said in answer.json()["detail"]
    assert client.get(f"/api/projects/{project}/files").json() == []


def test_a_scan_is_refused_and_never_sent_away(monkeypatch: pytest.MonkeyPatch) -> None:
    def scanned(*given: object, **more: object) -> str:
        assert not more  # nothing that would let a service read it
        problem = anydoc.NeedsOcrError("scan")
        problem.pages, problem.page_count = pages, 3
        raise problem

    monkeypatch.setattr(files.anydoc, "to_markdown_bytes", scanned)
    pages = [1, 2, 3]
    with pytest.raises(files.FileProblem, match="It is a scan"):
        files.read("lease.pdf", b"")
    pages = [2]
    with pytest.raises(files.FileProblem, match="scans or pictures: 2"):
        files.read("lease.pdf", b"")


def test_a_table_in_a_pdf_keeps_its_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    torn = "|01-02|Rent||\n|--|--|--|\n\n|||950.00|"
    given: list[object] = []

    def run(command: list[str], **more: object) -> subprocess.CompletedProcess[bytes]:
        given.append(more["input"])
        return subprocess.CompletedProcess(command, 0, b"01-02 Rent    950.00  \n\n\f")

    monkeypatch.setattr(files.anydoc, "to_markdown_bytes", lambda *_: torn)
    monkeypatch.setattr(files.shutil, "which", lambda _: "/usr/bin/pdftotext")
    monkeypatch.setattr(files.subprocess, "run", run)
    assert files.read("a.pdf", b"%PDF-1.4") == "01-02 Rent    950.00" and given == [b"%PDF-1.4"]
    monkeypatch.setattr(files.shutil, "which", lambda _: None)
    assert files.read("a.pdf", b"%PDF-1.4") == torn
    assert files.read("a.docx", b"") == torn and len(given) == 1


@pytest.mark.python_only
def test_a_file_that_is_too_large_is_refused(
    client: TestClient, project: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projects, "LARGEST", 1024**2)
    assert put(client, project, "big.txt", b"a" * (1024**2 + 1)).status_code == 413


def test_names_and_plain_text() -> None:
    assert files.tidy("C:\\Users\\me\\my\n  lease.pdf") == "my lease.pdf"
    assert files.tidy("../../etc/passwd") == "passwd"
    assert files.read("a.txt", "Prix : 5 €".encode("utf-16")) == "Prix : 5 €"
    assert files.read("a.md", b"\xef\xbb\xbf# Hi") == "# Hi"


def test_a_chat_reads_and_searches_the_files_of_its_project(
    client: TestClient, script: Script, project: str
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
    steps = ask(client, project)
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
    client: TestClient, script: Script, project: str
) -> None:
    seen = script([[Delta(content="Hi")]] * 3)
    ask(client, project)
    put(client, project, "a.txt", b"Hello")
    settings.change({"web_search": True})
    ask(client, project)
    other = client.post("/api/conversations").json()["id"]
    client.post(f"/api/conversations/{other}/messages", json={"content": "Look"})
    offered = [{tool["function"]["name"] for tool in request.tools} for request in seen]
    assert ["read_file" in names for names in offered] == [False, True, False]
    assert "Never put a name, an address, an amount" in str(seen[1].messages[0]["content"])
    assert {tool.name for tool in tools.FILES} == {"search_files", "read_file"}

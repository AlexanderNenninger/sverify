"""`scripts/ci/docs_versions.py` puts each version's docs together under one selector (#2605)."""

import hashlib
import html
import importlib.util
import json
import re
import sys

import pytest

from _repo import ROOT, needs_repo

SCRIPT = ROOT / "python" / "scripts" / "ci" / "docs_versions.py"

pytestmark = needs_repo


@pytest.fixture(scope="module")
def dv():
    spec = importlib.util.spec_from_file_location("docs_versions", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["docs_versions"] = module
    spec.loader.exec_module(module)
    return module


def _map(text: str) -> dict:
    m = re.search(r"""<meta name="gd-version-map" content=(?:"([^"]*)"|'([^']*)')>""", text)
    assert m
    return json.loads(html.unescape(m.group(1) or m.group(2)))


def test_releases_newest_patch_per_minor(dv):
    tags = ["v0.8.3", "v0.9.0", "v0.10.0", "v0.10.1", "v0.10.1rc1", "nightly", "v1.0.0"]
    got = [r.ref for r in dv.releases(tags, first=(0, 9))]
    assert got == ["v1.0.0", "v0.10.1", "v0.9.0"]
    assert dv.releases(tags, first=(0, 9))[1].tag == "0.10"


def _index(dv, root, releases: dict[str, list[str]], yanked: str = "") -> str:
    """PyPI's JSON API in `root`: each version with the files of its packages."""
    projects: dict[str, dict] = {}
    for version, packages in releases.items():
        for package in packages:
            name = dv.check_inventory.PACKAGES[package][0]
            names = [
                p.replace("-*.whl", "-py3-none-any.whl").replace("*", "_")
                for p in dv.check_inventory.expected(version, [package])
            ]
            files = [{"filename": n, "yanked": version == yanked} for n in names]
            projects.setdefault(name.replace("_", "-"), {})[version] = files
    for name, files in projects.items():
        (root / name).mkdir(parents=True)
        (root / name / "json").write_text(json.dumps({"releases": files}), encoding="utf-8")
    return root.as_uri()


def test_on_pypi_drops_a_tag_pypi_lacks(dv, tmp_path, monkeypatch, capsys):
    """A tag whose upload failed, stopped midway or was yanked is no release (#3719, #4259),
    nor is one that lacks a file of another package (#6101)."""
    pins = {"v0.9.0": ["core", "dbt", "spark"]}
    monkeypatch.setattr(dv, "packages", lambda ref: pins.get(ref, ["core", "dbt", "snowflake"]))
    whole = ["core", "dbt", "snowflake"]
    url = _index(
        dv,
        tmp_path,
        {
            "0.9.0": ["core", "dbt", "spark"],  # from before Snowflake's package
            "0.10.0": whole,
            "0.10.1": ["core", "snowflake"],
            "0.11.0": whole,
            "0.11.1": ["dbt", "snowflake"],
            "0.12.0": ["core", "dbt"],
        },
        yanked="0.10.0",
    )
    index = tmp_path / "sverify" / "json"
    found = json.loads(index.read_text(encoding="utf-8"))
    found["releases"]["0.12.1"] = found["releases"]["0.11.0"][:1]
    index.write_text(json.dumps(found), encoding="utf-8")
    tags = ["v0.8.0", "nightly", "v0.9.0", "v0.10.0", "v0.10.1", "v0.11.0", "v0.11.1", "v0.12.0"]
    assert dv.on_pypi([*tags, "v0.12.1"], url) == ["v0.9.0", "v0.11.0"]
    said = capsys.readouterr().out
    assert "::warning::v0.10.1 is not listed, PyPI lacks sverify_dbt-0.10.1-*.whl" in said
    assert "v0.8.0" not in said and said.count("::warning::") == 5


def test_a_failed_lookup_lists_nothing(dv, tmp_path, monkeypatch):
    monkeypatch.setattr(dv, "packages", lambda ref: ["core", "dbt"])
    with pytest.raises(OSError):  # no file for sverify-dbt
        dv.on_pypi(["v0.9.0"], _index(dv, tmp_path, {"0.9.0": ["core"]}))


def test_the_packages_of_a_release_are_those_its_extras_pin(dv, monkeypatch):
    pyproject = (ROOT / "python" / "pyproject.toml").read_text(encoding="utf-8")
    monkeypatch.setattr(dv, "_git", lambda *args: pyproject)
    assert set(dv.packages("v1.0.0")) == dv.check_inventory.PACKAGES.keys()


def test_no_release_on_pypi_builds_no_site(dv, tmp_path, monkeypatch):
    """The site would have no home page, and the store would lose its versions (#6096)."""
    monkeypatch.setattr(dv, "_git", lambda *args: "v0.9.0")
    monkeypatch.setattr(dv, "on_pypi", lambda tags: [])
    monkeypatch.setattr(sys, "argv", ["x", "--store", f"{tmp_path}/s", "--out", "o", "--pypi"])
    with pytest.raises(SystemExit, match="no complete release"):
        dv.main()
    assert not (tmp_path / "s").exists()


def test_a_tag_that_was_moved_builds_no_site(dv, tmp_path, monkeypatch):
    """The page's badge would name the commit's version, and the selector the tag's (#6102)."""
    (tmp_path / "BUILT.json").write_text('{"latest": {"commit": "a" }}', encoding="utf-8")
    monkeypatch.setattr(dv, "_git", lambda *args: "b" * 40)
    monkeypatch.setattr(dv, "_project", lambda ref: {"version": "0.10.0.dev0"})
    rels = dv.releases(["v0.9.0"])
    with pytest.raises(SystemExit, match=r"v0\.9\.0 is at b{9}, which is version 0\.10\.0\.dev0"):
        dv.update(tmp_path, rels, dv.versions_config(rels), None)
    assert (tmp_path / "BUILT.json").read_text(encoding="utf-8") == '{"latest": {"commit": "a" }}'


def test_versions_config_and_slots(dv):
    rels = dv.releases(["v0.9.0", "v0.10.1"])
    config = dv.versions_config(rels)
    assert config == [
        {"tag": "dev", "label": "dev", "prerelease": True},
        {"tag": "0.10", "label": "0.10.1", "latest": True},
        {"tag": "0.9", "label": "0.9.0"},
    ]
    assert [dv.slot(rels, v["tag"]) for v in config] == ["v/dev", "latest", "v/0.9"]


def _page(version: str) -> str:
    meta = '<meta name="gd-version-map" content="{&quot;versions&quot;:[],&quot;pages&quot;:{}}">'
    return f"<html><head>{meta}</head><body>{version}</body></html>"


def test_assemble_rewrites_every_page(dv, tmp_path):
    rels = dv.releases(["v0.9.0", "v0.10.1"])
    config = dv.versions_config(rels)
    store = tmp_path / "store"
    for slot, files in {
        "latest": ["index.html", "reference/index.html", "reference/Contract.html"],
        "v/0.9": ["index.html", "reference/index.html"],
        "v/dev": ["index.html", "reference/index.html", "reference/Contract.html", "new.html"],
    }.items():
        for f in files:
            (store / slot / f).parent.mkdir(parents=True, exist_ok=True)
            (store / slot / f).write_text(_page(slot), encoding="utf-8")
    # A version built by Great Docs also holds its own alias folders, which are dropped.
    (store / "latest" / "v" / "latest").mkdir(parents=True)
    (store / "latest" / "v" / "latest" / "index.html").write_text("absolute", encoding="utf-8")

    out = tmp_path / "site"
    old = '<a href="https://AlexanderNenninger.github.io/substrait-lean/ledgers/">ledgers</a>'
    (store / "v/0.9/ledgers.html").write_text(_page("v/0.9") + old, encoding="utf-8")
    (store / "v/0.9/sitemap.xml").write_text(
        "<loc>https://alexandernenninger.github.io/substrait-lean/</loc>", encoding="utf-8"
    )
    site = "https://alexandernenninger.github.io/sverify/"
    assert dv.assemble(store, out, config, rels, site) == 11
    assert f'href="{site}ledgers/"' in (out / "v/0.9/ledgers.html").read_text(encoding="utf-8")
    assert (out / "v/0.9/sitemap.xml").read_text(encoding="utf-8") == f"<loc>{site}</loc>"
    # The schemas are served once, at the site's root (#3330).
    assert (out / "schemas" / "refresh" / "2.json").is_file()
    assert not list((out / "v").rglob("schemas"))

    manifest = _map((out / "v" / "0.9" / "index.html").read_text(encoding="utf-8"))
    assert manifest == json.loads((out / "_version_map.json").read_text(encoding="utf-8"))
    assert [(v["tag"], v["path_prefix"]) for v in manifest["versions"]] == [
        ("dev", "v/dev"),
        ("0.10", ""),
        ("0.9", "v/0.9"),
    ]
    pages = manifest["pages"]
    assert pages["reference/Contract.html"] == ["dev", "0.10"]
    assert pages["reference/"] == pages["reference/index.html"] == ["dev", "0.10", "0.9"]
    assert pages[""] == ["dev", "0.10", "0.9"]
    assert pages["new.html"] == ["dev"]
    assert (
        (out / "reference" / "Contract.html")
        .read_text(encoding="utf-8")
        .endswith("latest</body></html>")
    )
    assert "url=../../" in (out / "v" / "latest" / "index.html").read_text(encoding="utf-8")
    assert not (out / "v" / "0.9" / "v").exists()


def test_rewrite_quotes_the_map_once(dv):
    manifest = {"versions": [{"tag": "dev", "label": "it's <dev> & co"}], "pages": {}}
    page = dv.rewrite_version_map(_page("dev"), manifest)
    assert _map(page) == manifest
    assert _map(dv.rewrite_version_map(page, {"versions": [], "pages": {}})) == {
        "versions": [],
        "pages": {},
    }


def test_rewrite_leaves_pages_without_a_map(dv):
    text = "<html><head></head></html>"
    assert dv.rewrite_version_map(text, {"versions": [], "pages": {}}) == text


def test_prepare_lays_the_brand_over_an_old_tree(dv, tmp_path):
    yaml = pytest.importorskip("yaml")
    py = tmp_path / "python"
    py.mkdir()
    old = {"module": "sverify", "navbar_style": "sky", "jupyter": "python3", "parser": "numpy"}
    (py / "great-docs.yml").write_text(yaml.safe_dump(old), encoding="utf-8")
    old_repo = "https://github.com/AlexanderNenninger/substrait-lean"
    (py / "pyproject.toml").write_text(
        '[project]\nname = "sverify"\n\n[project.urls]\n'
        'Documentation = "https://alexandernenninger.github.io/substrait-lean/"\n'
        f'Source = "{old_repo}"\nChat = "https://chat.test/"\n',
        encoding="utf-8",
    )
    config = dv.versions_config(dv.releases(["v0.10.1"]))
    dv.prepare(tmp_path, config)
    cfg = yaml.safe_load((py / "great-docs.yml").read_text(encoding="utf-8"))
    ours = dv.project_urls(ROOT / "python" / "pyproject.toml")
    theirs = dv.project_urls(py / "pyproject.toml")
    assert ours["Source"] != old_repo
    assert theirs == {
        "Documentation": ours["Documentation"],
        "Source": ours["Source"],
        "Chat": "https://chat.test/",
    }
    assert cfg["site_url"] == ours["Documentation"]
    assert cfg["seo"]["canonical"]["base_url"] == ours["Documentation"]
    assert "navbar_style" not in cfg and "jupyter" not in cfg
    assert cfg["parser"] == "numpy" and cfg["versions"] == config
    assert cfg["favicon"] == "assets/favicon.svg"
    assert (py / "assets" / "logo.svg").is_file()
    for script in ("docs_no_web_fonts.py", "docs_navbar.py"):
        assert (py / "scripts" / "ci" / script).is_file()


def test_icons_get_their_hash(dv, tmp_path):
    (tmp_path / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / "logo.svg").write_text("<svg/>", encoding="utf-8")
    hashes = dv.icon_hashes(tmp_path)
    assert list(hashes) == ["favicon.svg"]
    page = (
        '<link rel="icon" type="image/svg+xml" href="https://x.test/sverify/favicon.svg">'
        '<link rel="icon" href="other.png"><link rel="stylesheet" href="favicon.svg">'
    )
    busted = dv.bust_icons(page, hashes)
    assert f'href="https://x.test/sverify/favicon.svg?v={hashes["favicon.svg"]}"' in busted
    assert '<link rel="icon" href="other.png">' in busted
    assert '<link rel="stylesheet" href="favicon.svg">' in busted
    assert dv.bust_icons(busted, hashes) == busted


def test_assemble_serves_archived_schemas_byte_for_byte(dv, tmp_path):
    """An archived schema keeps its `$id`, the address before the rename, and every byte."""
    store = tmp_path / "store"
    (store / "latest" / "schemas" / "extra").mkdir(parents=True)
    old = '{"$id": "https://alexandernenninger.github.io/substrait-lean/schemas/extra/1.json"}\n'
    (store / "latest" / "schemas" / "extra" / "1.json").write_text(old, encoding="utf-8")
    rels = dv.releases(["v0.10.1"])
    out = tmp_path / "site"
    dv.assemble(
        store, out, dv.versions_config(rels), rels, "https://alexandernenninger.github.io/sverify/"
    )
    assert (out / "schemas" / "extra" / "1.json").read_text(encoding="utf-8") == old
    archived = sorted(dv.SCHEMAS_ARCHIVE.glob("*/*.json"))
    assert archived
    for src in archived:
        served = out / "schemas" / src.parent.name / src.name
        assert "substrait-lean" in src.read_text(encoding="utf-8")
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        assert hashlib.sha256(served.read_bytes()).hexdigest() == digest


def _canonical_script(tag: str) -> str:
    """The script Great Docs 0.17 gives an older version's pages, as on the built site."""
    return (
        '<script>document.addEventListener("DOMContentLoaded",function(){'
        'var base="https://alexandernenninger.github.io/sverify";'
        "var path=window.location.pathname;"
        f'var prefix="/v/{tag}/";'
        "if(path.startsWith(prefix)){path=path.slice(prefix.length-1)}"
        'var link=document.createElement("link");link.rel="canonical";'
        "link.href=base+path;document.head.appendChild(link)});</script>"
    )


def test_an_older_version_links_the_latest_page_as_canonical(dv, tmp_path):
    rels = dv.releases(["v0.9.0", "v0.10.1"])
    store = tmp_path / "store"
    pages = {
        "latest": ["index.html", "reference/verify.html"],
        "v/dev": ["index.html", "reference/verify.html", "new.html", "myindex.html"],
    }
    for slot, files in pages.items():
        for f in files:
            (store / slot / f).parent.mkdir(parents=True, exist_ok=True)
            script = _canonical_script("dev") if slot == "v/dev" else ""
            (store / slot / f).write_text(_page(slot) + script, encoding="utf-8")
    out = tmp_path / "site"
    site = "https://alexandernenninger.github.io/sverify/"
    dv.assemble(store, out, dv.versions_config(rels), rels, site)

    def link(page):
        text = (out / page).read_text(encoding="utf-8")
        assert "DOMContentLoaded" not in text
        return re.findall(r'<link rel="canonical" href="([^"]*)">', text)

    assert link("v/dev/index.html") == [site]
    assert link("v/dev/reference/verify.html") == [f"{site}reference/verify.html"]
    assert link("v/dev/new.html") == [f"{site}v/dev/new.html"]
    assert link("v/dev/myindex.html") == [f"{site}v/dev/myindex.html"]
    assert link("reference/verify.html") == []


#: The page Quarto writes at a moved page's old address (`aliases:`), as quarto 1.11 does.
QUARTO_ALIAS_PAGE = """<html xmlns="http://www.w3.org/1999/xhtml">
<head>
  <title>Redirect</title>
  <script type="text/javascript">
    var redirects = {"":"portable-semantics.html"};
    window.location.replace(redirects[""]);
  </script>
  <link rel="canonical" href="https://alexandernenninger.github.io/sverify/semantics/reference-semantics.html">
</head>
<body>
</body>
</html>
"""


def test_a_moved_page_redirects_with_a_refresh_and_names_the_new_page(dv, tmp_path):
    rels = dv.releases(["v0.9.0", "v0.10.1"])
    store = tmp_path / "store"
    for slot in ("latest", "v/dev"):
        (store / slot / "index.html").parent.mkdir(parents=True, exist_ok=True)
        (store / slot / "index.html").write_text(_page(slot), encoding="utf-8")
    moved = store / "v/dev/semantics"
    moved.mkdir(parents=True)
    (moved / "portable-semantics.html").write_text(_page("v/dev"), encoding="utf-8")
    (moved / "reference-semantics.html").write_text(QUARTO_ALIAS_PAGE, encoding="utf-8")
    out = tmp_path / "site"
    site = "https://alexandernenninger.github.io/sverify/"
    dv.assemble(store, out, dv.versions_config(rels), rels, site)

    text = (out / "v/dev/semantics/reference-semantics.html").read_text(encoding="utf-8")
    assert '<meta http-equiv="refresh" content="0; url=portable-semantics.html">' in text
    assert re.findall(r'<link rel="canonical" href="([^"]*)">', text) == [
        f"{site}v/dev/semantics/portable-semantics.html"
    ]
    assert "location.hash" in text and "reference-semantics" not in text

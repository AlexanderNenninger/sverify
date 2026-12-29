"""Build the docs site with a version switcher: each release's docs from its own tree (#2605).

The site's root shows the latest release, and each older minor release and `main` (as
"dev") have a folder under `v/<tag>/`. Great Docs' selector in the navbar lists them all.
Great Docs builds every version of its `versions:` list from the current tree, with only the
API reference taken from a tag (GD-1, `docs/upstream/bugs/`), and every build renders every
version again. So each version is built here from its own tree, once, and kept:

- The versions: the newest patch of each minor release from `FIRST` on, from the
  repository's `v*` tags, the newest of them the latest, and `main` as "dev".
- The store, a directory the Docs workflow keeps on the `docs-versions` branch, holds each
  version's built site: `latest/`, built for the site's root, and `v/<tag>/` for the others.
  `BUILT.json` records the tag and commit each was built from.
- A build adds what the store lacks or holds from another commit. Each version is built in a
  `git worktree` of its tag, with its own lock file, the brand of this tree (`BRAND_KEYS`,
  `python/assets/`), its project URLs and the versions' list, and a stand-in for
  the checker, which no page runs, so no Lean build is needed. Outside a tag's run, `dev` is
  built from `HEAD`; a tag's run keeps the stored `dev`.
- The site is the store's versions put together. Great Docs writes the versions' list into
  every page when it builds it (`<meta name="gd-version-map">`) without the pages each
  version has (also GD-1), so the selector would always open the other version's home page; the
  site's pages get the current list and every version's pages instead.

    python scripts/ci/docs_versions.py --store STORE --out great-docs/_site [--rebuild] [--pypi]

`--rebuild` builds every version again, for a change to the brand or the build. `--pypi` keeps
only the tags whose release PyPI serves, every package of it, so a tag whose upload failed
never becomes the latest (#3719, #6101); the Docs workflow's deploying runs pass it. Where
that leaves no release, the build fails and the live site stays as it is (#6096). So does a
tag that names another version than its commit (#6102).
"""

from __future__ import annotations

import argparse
import fnmatch
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "python" / "scripts" / "release"))

import check_inventory  # noqa: E402

#: sverify's JSON schemas, and those of formats released before the current one
#: as each last shipped (#3330).
SCHEMAS = REPO / "python" / "src" / "sverify" / "schemas"
SCHEMAS_ARCHIVE = REPO / "docs" / "schemas-archive"
#: The schemas the site serves: the formats sverify writes for others to read.
PUBLISHED_SCHEMAS = ("openlineage-contract-facet", "refresh", "quarantine", "cli", "report")
#: The oldest minor release with a page of its own.
FIRST = (0, 9)
#: The options of this tree's `great-docs.yml` that make up the brand, laid over every version.
BRAND_KEYS = (
    "logo",
    "favicon",
    "navbar_color",
    "accent_color",
    "site",
    "pre_render",
    "social_cards",
)
DEV = "dev"
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
VERSION_MAP = re.compile(r"""<meta name="gd-version-map" content=("[^"]*"|'[^']*')>""")
#: The site's address before the repository's rename (#3321), which releases from before it
#: still name in their pages; it no longer serves anything.
OLD_SITE = re.compile(r"https://alexandernenninger\.github\.io/substrait-lean/", re.IGNORECASE)
#: The built files that can name the site's address.
TEXT_FILES = (".html", ".xml", ".txt", ".md", ".json")
# Great Docs gives an older version's pages a script that adds their canonical link, the
# latest version's address, by cutting `/v/<tag>/` off the front of the page's path; on a
# project site the path starts with the project's name, so the link named it twice.
CANONICAL_SCRIPT = re.compile(
    r'<script>document\.addEventListener\("DOMContentLoaded",function\(\)\{var base="[^"]*";'
    r'[^<]*?link\.rel="canonical";[^<]*</script>'
)
#: The page Quarto writes at a moved page's old address (`aliases:`, `docs_pages.MOVED`): a
#: script alone, and a canonical link to the old address itself. `assemble` puts a plain
#: redirect in its place.
QUARTO_ALIAS = re.compile(r'<title>Redirect</title>.*?var redirects = \{"":"([^"]+)"\};', re.S)
#: A page's links to its icons, whose address gets the icon's hash (`bust_icons`).
ICON_LINK = re.compile(
    r'(<link rel="(?:icon|shortcut icon|apple-touch-icon)"[^>]*? href=")([^"?]*)(")'
)


@dataclass(frozen=True)
class Release:
    """The newest release of a minor version: `v0.10.1` has the folder `0.10`."""

    major: int
    minor: int
    patch: int

    @property
    def tag(self) -> str:
        return f"{self.major}.{self.minor}"

    @property
    def label(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @property
    def ref(self) -> str:
        return f"v{self.label}"


def releases(tags: Iterable[str], first: tuple[int, int] = FIRST) -> list[Release]:
    """The newest release of each minor version from `first` on, newest first."""
    newest: dict[tuple[int, int], Release] = {}
    for name in tags:
        if m := TAG.match(name):
            r = Release(*map(int, m.groups()))
            key = (r.major, r.minor)
            if key >= first and (key not in newest or r.patch > newest[key].patch):
                newest[key] = r
    return sorted(newest.values(), key=lambda r: (r.major, r.minor), reverse=True)


#: PyPI's JSON API: a project's `releases` maps each version to its files.
PYPI = "https://pypi.org/pypi"


def _project(ref: str) -> dict[str, Any]:
    """The `[project]` table of sverify's `pyproject.toml` at `ref`."""
    return tomllib.loads(_git("show", f"{ref}:python/pyproject.toml"))["project"]


def packages(ref: str) -> list[str]:
    """The packages of the release at `ref`, as `check_inventory.PACKAGES` names them:
    sverify, sverify-dbt and the engine packages that sverify's extras pin."""
    extras = _project(ref)["optional-dependencies"].values()
    pins = (re.match(r"sverify-(\w+)(\[\w+\])?==", d) for deps in extras for d in deps)
    return ["core", "dbt", *sorted({m[1] for m in pins if m})]


def on_pypi(tags: Iterable[str], url: str = PYPI) -> list[str]:
    """The `tags` from `FIRST` on whose release PyPI serves completely: every file that the
    Wheels workflow uploads for its packages, none yanked. A tag left out gets a warning."""

    @functools.cache
    def served(name: str) -> list[str]:
        with urllib.request.urlopen(f"{url}/{name.replace('_', '-')}/json", timeout=30) as r:
            files = json.load(r)["releases"].values()
        return [f["filename"] for release in files for f in release if not f["yanked"]]

    found = []
    for tag in tags:
        if not (m := TAG.match(tag)) or (int(m[1]), int(m[2])) < FIRST:
            continue
        lacking = [
            pattern
            for package in packages(tag)
            for pattern in check_inventory.expected(tag.removeprefix("v"), [package])
            if not fnmatch.filter(served(check_inventory.PACKAGES[package][0]), pattern)
        ]
        if lacking:
            print(f"::warning::{tag} is not listed, PyPI lacks {', '.join(lacking)}")
        else:
            found.append(tag)
    return found


def versions_config(rels: list[Release]) -> list[dict[str, Any]]:
    """Great Docs' `versions:` list: `dev`, then the releases, the newest the latest."""
    config: list[dict[str, Any]] = [{"tag": DEV, "label": DEV, "prerelease": True}]
    for i, r in enumerate(rels):
        config.append({"tag": r.tag, "label": r.label, **({"latest": True} if i == 0 else {})})
    return config


def slot(rels: list[Release], tag: str) -> str:
    """The store's folder of version `tag`: `latest` for the newest release, else `v/<tag>`."""
    return "latest" if rels and tag == rels[0].tag else f"v/{tag}"


def pages(site: Path) -> list[str]:
    """The pages of a built version, relative to its root, without other versions' folders."""
    found = []
    for page in site.rglob("*.html"):
        rel = page.relative_to(site).as_posix()
        if not rel.startswith("v/"):
            found.append(rel)
    return sorted(found)


def version_map(config: list[dict[str, Any]], pages_of: Mapping[str, list[str]]) -> dict:
    """What the selector reads: the versions, and for each page the versions that have it.

    A page is listed under its path and, for an `index.html`, its folder's path too, since
    the selector looks a page up by the address the reader is on.
    """
    versions = []
    for v in config:
        entry = {"tag": v["tag"], "label": v["label"]}
        entry["path_prefix"] = "" if v.get("latest") else f"v/{v['tag']}"
        for flag in ("latest", "prerelease"):
            if v.get(flag):
                entry[flag] = True
        versions.append(entry)
    by_page: dict[str, list[str]] = {}
    for v in config:
        for page in pages_of.get(v["tag"], []):
            keys = [page]
            if page.endswith("index.html"):
                keys.append(page.removesuffix("index.html"))
            for key in keys:
                by_page.setdefault(key, []).append(v["tag"])
    return {"versions": versions, "pages": dict(sorted(by_page.items()))}


def rewrite_version_map(text: str, manifest: dict) -> str:
    """`text`, a page, with its `gd-version-map` replaced by `manifest`.

    The attribute is single-quoted: JSON's double quotes then need no escape, which
    keeps the map, repeated on every page, about a third smaller.
    """
    content = json.dumps(manifest, separators=(",", ":"))
    content = content.replace("&", "&amp;").replace("'", "&#39;").replace("<", "&lt;")
    return VERSION_MAP.sub(lambda _: f"<meta name=\"gd-version-map\" content='{content}'>", text)


def icon_hashes(site: Path) -> dict[str, str]:
    """The icons at the site's root, each with a short hash of its content."""
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:10]
        for p in sorted(site.glob("*"))
        if p.is_file() and p.name.startswith(("favicon", "apple-touch-icon"))
    }


def bust_icons(text: str, hashes: Mapping[str, str]) -> str:
    """`text`, a page, with `?v=<hash>` on its links to the icons in `hashes`.

    Browsers keep an icon long after the page's cache expires, so a changed icon needs a
    new address for them to load it.
    """

    def tag(m: re.Match[str]) -> str:
        name = m.group(2).rsplit("/", 1)[-1]
        if name not in hashes:
            return m.group(0)
        return f"{m.group(1)}{m.group(2)}?v={hashes[name]}{m.group(3)}"

    return ICON_LINK.sub(tag, text)


def _redirect(target: str, canonical: str | None = None, keep_hash: bool = False) -> str:
    """A page that sends its reader to `target`, and names `canonical` (`target` by
    default) as the page search engines keep. With `keep_hash`, a script carries the
    link's query and `#anchor` along, which the refresh alone drops."""
    script = (
        f'<script>location.replace("{target}"+location.search+location.hash)</script>\n'
        if keep_hash
        else ""
    )
    return (
        f'<!DOCTYPE html>\n<meta charset="utf-8">\n{script}<meta http-equiv="refresh" '
        f'content="0; url={target}">\n<link rel="canonical" href="{canonical or target}">\n'
        f'<a href="{target}">{target}</a>\n'
    )


def assemble(
    store: Path,
    out: Path,
    config: list[dict[str, Any]],
    rels: list[Release],
    site: str | None = None,
) -> int:
    """Put the stored versions together into `out`; the number of pages changed.

    Every page gets the full version map and its icons' hashes (`bust_icons`), and with
    `site`, the site's address, every built file names `site` in place of `OLD_SITE`, except
    the schemas: an archived schema is served byte for byte, its `$id` included. An older
    version's page gets a canonical link in place of Great Docs' script (`canonical`).
    """
    if out.exists():
        shutil.rmtree(out)
    pages_of: dict[str, list[str]] = {}
    for v in config:
        src = store / slot(rels, v["tag"])
        if not src.is_dir():
            continue
        dest = out if src.name == "latest" else out / "v" / v["tag"]
        shutil.copytree(src, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("v"))
        pages_of[v["tag"]] = pages(src)
    manifest = version_map(config, pages_of)
    icons = icon_hashes(out)
    changed = 0
    for page in out.rglob("*"):
        if page.suffix not in TEXT_FILES or "schemas" in page.relative_to(out).parts:
            continue
        if not page.is_file():
            continue
        text = page.read_text(encoding="utf-8")
        new = OLD_SITE.sub(site, text) if site else text
        if page.suffix == ".html":
            new = bust_icons(rewrite_version_map(new, manifest), icons)
            if site:
                link = f'<link rel="canonical" href="{canonical(out, page, site)}">'
                new = CANONICAL_SCRIPT.sub(lambda _, link=link: link, new)
            if moved := QUARTO_ALIAS.search(new):
                target = moved[1]
                there = Path(os.path.normpath(page.parent / target))
                new = _redirect(target, canonical(out, there, site) if site else None, True)
        if new != text:
            page.write_text(new, encoding="utf-8")
            changed += 1
    (out / "_version_map.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    for alias in ("latest", "stable"):
        (out / "v" / alias).mkdir(parents=True, exist_ok=True)
        (out / "v" / alias / "index.html").write_text(_redirect("../../"), encoding="utf-8")
    publish_schemas(out)
    return changed


def canonical(out: Path, page: Path, site: str) -> str:
    """The canonical address of `page`, a page of the site in `out`: the latest version's
    page at the same path if there is one, else the page's own, `site` in front."""
    rel = page.relative_to(out).parts
    if rel[:1] == ("v",) and len(rel) > 2 and out.joinpath(*rel[2:]).is_file():
        rel = rel[2:]
    path = "/".join(rel)
    return site + (path[: -len("index.html")] if rel[-1] == "index.html" else path)


# -- schemas -------------------------------------------------------------------


def schema_versions(schema: dict[str, Any]) -> list[int]:
    """The format versions `schema` validates: its `format` property's `const`
    or `enum`, or the version its `$id` names."""
    fmt = schema.get("properties", {}).get("format", {})
    if "const" in fmt:
        return [fmt["const"]]
    if "enum" in fmt:
        return sorted(fmt["enum"])
    m = re.search(r"/(\d+)\.json$", schema["$id"])
    if m is None:
        raise ValueError(f"{schema['$id']}: no format version in the schema or its $id")
    return [int(m[1])]


def publish_schemas(out: Path) -> list[Path]:
    """Serve each published schema at `out/schemas/<name>/<version>.json`, once
    at the site's root, for every format version it validates, so a version
    stays served after a newer one arrives. A version a release shipped with a
    schema of its own is served from `docs/schemas-archive/`, byte for byte.
    The files are copies: their `$id`s stay names (#3330)."""
    written = []
    for name in PUBLISHED_SCHEMAS:
        archived = {int(p.stem): p for p in (SCHEMAS_ARCHIVE / name).glob("*.json")}
        src = SCHEMAS / f"{name}.schema.json"
        current = schema_versions(json.loads(src.read_text(encoding="utf-8")))
        for v in sorted({*archived, *current}):
            dest = out / "schemas" / name / f"{v}.json"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(archived.get(v, src), dest)
            written.append(dest)
    return written


# -- building one version ------------------------------------------------------


def _run(cmd: list[str], cwd: Path, env: Mapping[str, str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, env=dict(env), check=True)


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO, check=True, capture_output=True, text=True
    ).stdout.strip()


def project_urls(pyproject: Path) -> dict[str, str]:
    """A `pyproject.toml`'s `[project.urls]`: the site (`Documentation`), the repository."""
    return tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["urls"]


def prepare(tree: Path, config: list[dict[str, Any]]) -> None:
    """Give `tree`'s docs this tree's brand, the project's URLs and the versions' list.

    Great Docs takes the site's address from `site_url` in places and from `pyproject.toml`'s
    `[project.urls]` in others (`Documentation` for the icon, the repository for the canonical
    URLs and the sitemap), so both get this tree's: a release from before the repository's
    rename would otherwise link them to the old address.
    """
    import yaml  # Great Docs brings it; the tests of the rest run without it.

    py = tree / "python"
    urls = project_urls(REPO / "python" / "pyproject.toml")
    pyproject = py / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    for key, old in project_urls(pyproject).items():
        if key in urls:
            text = text.replace(f'"{old}"', f'"{urls[key]}"')
    pyproject.write_text(text, encoding="utf-8")
    ours = yaml.safe_load((REPO / "python" / "great-docs.yml").read_text(encoding="utf-8"))
    cfg = yaml.safe_load((py / "great-docs.yml").read_text(encoding="utf-8"))
    for key in ("navbar_style", "jupyter"):  # Dropped with the brand (#3320).
        cfg.pop(key, None)
    for key in BRAND_KEYS:
        if key in ours:
            cfg[key] = ours[key]
    cfg["site_url"] = urls["Documentation"]
    # The address of the canonical links, the sitemap and robots.txt; without it Great Docs
    # spells the host after the repository's owner, with capitals.
    cfg.setdefault("seo", {}).setdefault("canonical", {})["base_url"] = urls["Documentation"]
    cfg["versions"] = config
    (py / "great-docs.yml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    shutil.copytree(REPO / "python" / "assets", py / "assets", dirs_exist_ok=True)
    scripts = ours.get("pre_render", [])
    for script in [scripts] if isinstance(scripts, str) else scripts:  # A release may lack them.
        (py / script).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / "python" / script, py / script)


def _script(py: Path, name: str) -> Path:
    """A docs script of `py`, under `scripts/ci/` or, before 0.10, `scripts/`."""
    for path in (py / "scripts" / "ci" / name, py / "scripts" / name):
        if path.is_file():
            return path
    raise FileNotFoundError(f"{py}: no {name}")


def build(ref: str, tag: str, latest: bool, config: list[dict[str, Any]], work: Path) -> Path:
    """Build version `tag` from `ref` in a worktree under `work`; its site's folder."""
    tree = work / tag
    _git("worktree", "add", "--force", "--detach", str(tree), ref)
    prepare(tree, config)
    py = tree / "python"
    stand_in = work / "substrait-check"
    stand_in.touch()
    env = {
        k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")
    }
    env["SVERIFY_PREBUILT_CHECKER"] = str(stand_in)
    # The version badge names a release on a tag's build, the development version otherwise.
    env["GITHUB_REF_TYPE"] = "branch" if tag == DEV else "tag"
    uv = ["uv", "run", "--no-sync", "--project", str(py)]
    _run(["uv", "sync", "--locked", "--project", str(py), "--group", "docs"], tree, env)
    _run([*uv, "python", str(_script(py, "docs_pages.py"))], py, env)
    _run(
        [*uv, "great-docs", "build", *(["--latest-only"] if latest else ["--versions", tag])],
        py,
        env,
    )
    _run([*uv, "python", str(_script(py, "docs_version_label.py"))], py, env)
    _run([*uv, "python", "scripts/ci/docs_no_web_fonts.py", "great-docs/_site"], py, env)
    site = py / "great-docs" / "_site"
    return site if latest else site / "v" / tag


def update(
    store: Path, rels: list[Release], config: list[dict[str, Any]], dev_ref: str | None
) -> list[str]:
    """Build what `store` lacks or holds from another commit; the versions built."""
    built_file = store / "BUILT.json"
    built = json.loads(built_file.read_text(encoding="utf-8")) if built_file.exists() else {}
    wanted: dict[str, tuple[str, str]] = {}  # slot -> (ref, commit)
    for r in rels:
        commit = _git("rev-list", "-n", "1", r.ref)
        if (version := _project(commit)["version"]) != r.label:
            sys.exit(f"{r.ref} is at {commit[:9]}, which is version {version}: was the tag moved?")
        wanted[slot(rels, r.tag)] = (r.ref, commit)
    if dev_ref or f"v/{DEV}" not in built:
        ref = dev_ref or "origin/main"
        wanted[f"v/{DEV}"] = (ref, _git("rev-parse", ref))
    else:
        wanted[f"v/{DEV}"] = (built[f"v/{DEV}"]["ref"], built[f"v/{DEV}"]["commit"])
    done = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        try:
            for name, (ref, commit) in wanted.items():
                if built.get(name, {}).get("commit") == commit and (store / name).is_dir():
                    continue
                tag = DEV if name == f"v/{DEV}" else name.removeprefix("v/")
                if name == "latest":
                    tag = rels[0].tag
                site = build(commit, tag, name == "latest", config, work)
                if (store / name).exists():
                    shutil.rmtree(store / name)
                shutil.copytree(site, store / name, ignore=shutil.ignore_patterns("v"))
                built[name] = {"ref": ref, "commit": commit}
                done.append(f"{tag} ({ref})")
        finally:
            _git("worktree", "prune")
    for name in list(built):
        if name not in wanted:
            shutil.rmtree(store / name, ignore_errors=True)
            del built[name]
    built_file.write_text(json.dumps(built, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rebuild", action="store_true", help="build every version again")
    parser.add_argument("--pypi", action="store_true", help="only the releases PyPI serves")
    args = parser.parse_args()
    tags = _git("tag", "--list", "v*").split()
    if args.pypi:
        tags = on_pypi(tags)
    rels = releases(tags)
    if args.pypi and not rels:
        sys.exit("PyPI serves no complete release, so the site would have no home page")
    config = versions_config(rels)
    on_tag = os.environ.get("GITHUB_REF_TYPE") == "tag"
    args.store.mkdir(parents=True, exist_ok=True)
    if args.rebuild:
        (args.store / "BUILT.json").unlink(missing_ok=True)
    done = update(args.store, rels, config, dev_ref=None if on_tag else "HEAD")
    print("built:", ", ".join(done) or "nothing, the store is up to date")
    site = project_urls(REPO / "python" / "pyproject.toml")["Documentation"]
    n = assemble(args.store, args.out, config, rels, site)
    print(f"versions: {', '.join(v['label'] for v in config)}; version map set on {n} pages")


if __name__ == "__main__":
    main()

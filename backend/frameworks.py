from release_names import allocate, folder, note
import re, uuid
from fastapi import HTTPException
from pydantic import BaseModel, Field
from common import ROOT, read, dump, digest
from component_versions import get_component, publish_component, _scope, content_file

parts = ("user", "environment", "standard")
default = "builtin-v1"


def directory(domain, language):
    _scope("user", domain, language)
    return ROOT / "frameworks" / domain / language


def pins(d, l, key):
    return {k: get_component(k, d, l, key)[0]["fingerprint"] for k in parts}


def resolve(domain, language, key):
    try:
        base = directory(domain, language)
        if key == default:
            p = pins(domain, language, key)
            baseline = dict(
                id=key,
                name="τ 原版框架",
                domain=domain,
                language=language,
                pins=p,
                fingerprint=digest(p),
            )
            dest = base / folder("framework", key)
            if not (dest / "version.json").exists():
                dest.mkdir(parents=True, exist_ok=True)
                note(dest, "原始基线")
                dump(dest / "version.json", baseline)
            return baseline
        item = read(base / folder("framework", key) / "version.json")
        if (
            not item
            or item["id"] != key
            or item["pins"] != pins(domain, language, key)
            or digest(item["pins"]) != item["fingerprint"]
        ):
            raise ValueError("框架版本不属于当前范围或快照已改变，请重新发布")
        return item
    except ValueError as exc:
        raise HTTPException(409, str(exc))


class Release(BaseModel):
    semver: str = ""
    name: str = Field(min_length=1, max_length=80)
    domain: str
    language: str
    parent: str
    fingerprint: str
    user: dict
    standard: dict
    environment: dict | None = None


def install(app):
    @app.get("/api/frameworks")
    def listing(domain: str, language: str):
        return [resolve(domain, language, default)] + [
            read(p)
            for p in sorted(
                directory(domain, language).glob("framework-v*/version.json")
            )
            if p.parent.name != "framework-v1.0.0"
        ]

    @app.get("/api/frameworks/{key}")
    def detail(key: str, domain: str, language: str):
        item = resolve(domain, language, key)
        return dict(
            **item,
            **{
                k: read(get_component(k, domain, language, key)[1] / content_file(k))
                for k in ["user", "standard"]
            }
        )

    app.post("/api/frameworks")(publish_release)


def publish_release(body: Release):
    d, l, b = body.domain, body.language, body.parent
    parent = resolve(d, l, b)
    if body.fingerprint != parent["fingerprint"]:
        raise HTTPException(409, "基础框架已变化")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "框架名称不能为空")
    try:
        key = allocate("framework", directory(d, l), b, body.semver)
        dest = directory(d, l) / key
        dest.mkdir(exist_ok=False)
        for k in parts:
            publish_component(
                k,
                d,
                l,
                b,
                name,
                "",
                getattr(body, k),
                parent["pins"][k],
                release_id=key,
            )
        p = pins(d, l, key)
        item = dict(
            id=key,
            name=name,
            domain=d,
            language=l,
            pins=p,
            fingerprint=digest(p),
            parent=b,
            parent_fingerprint=parent["fingerprint"],
        )
        path = directory(d, l)
        path.mkdir(parents=True, exist_ok=True)
        note(dest, name, folder("framework", b))
        dump(dest / "version.json", item)
        return item
    except (ValueError, TypeError, KeyError, FileExistsError) as exc:
        raise HTTPException(400, str(exc))

"""The images a release publishes (S17.8.2), one list in web/install/images.json: each image's
name on ghcr.io and Docker Hub, the Dockerfile it is built from (from the repository's root, the
build context of every one), and what its Docker Hub repository shows, its short description
and its overview (docs/GENESIS.md §5). release.yml, web/release.sh, web/install/smoke.sh, the
base image's move (S17.8.5) and the TrueNAS lab read it, so another image is one entry here."""

import json
from dataclasses import dataclass
from pathlib import Path

from ... import paths

FILE = paths.WEB / "install" / "images.json"
# The overview's pull command names a release: the one given, or the newest the repository has.
VERSION_MARK = "{version}"


@dataclass(frozen=True)
class Image:
    name: str
    title: str
    dockerfile: str
    description: str
    overview_lines: tuple[str, ...]

    def overview(self, version: str) -> str:
        """The overview as Docker Hub keeps it, its pull command naming `version`."""
        return "\n".join(self.overview_lines).replace(VERSION_MARK, version)

    @property
    def dockerfile_path(self) -> Path:
        return paths.ROOT / self.dockerfile


@dataclass(frozen=True)
class Images:
    owner: str
    images: tuple[Image, ...]

    @property
    def names(self) -> list[str]:
        return [i.name for i in self.images]


def problems(data: object) -> list[str]:
    """What is wrong with the list's contents, each a line; none for a list the tools can read."""
    if not isinstance(data, dict):
        return ["the file must hold an object with owner and images"]
    out = []
    if not isinstance(data.get("owner"), str) or not data["owner"]:
        out.append("owner is required")
    images = data.get("images")
    if not isinstance(images, list) or not images:
        return [*out, "images must be a list of at least one image"]
    seen = set()
    for n, image in enumerate(images, 1):
        if not isinstance(image, dict):
            out.append(f"image {n} must be an object")
            continue
        name = image.get("name")
        # Each problem names the image by its name, or by its place when it has none.
        where = name if isinstance(name, str) and name else f"image {n}"
        if where == name:
            if name in seen:
                out.append(f"{name} is listed twice")
            seen.add(name)
        for key in ("name", "title", "dockerfile", "description"):
            if not isinstance(image.get(key), str) or not image[key]:
                out.append(f"{where}'s {key} is required")
        # Docker Hub's limit on a short description (its API refuses more).
        if isinstance(image.get("description"), str) and len(image["description"]) > 100:
            out.append(f"{where}'s description must be at most 100 characters")
        lines = image.get("overview")
        if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
            out.append(f"{where}'s overview must be a list of lines")
        elif not any(f":{VERSION_MARK}" in x for x in lines):
            out.append(f"{where}'s overview must show its pull command with :{VERSION_MARK}")
    return out


def parse(text: str) -> Images:
    data = json.loads(text)
    found = problems(data)
    if found:
        raise ValueError("; ".join(found))
    return Images(
        owner=data["owner"],
        images=tuple(
            Image(
                name=i["name"],
                title=i["title"],
                dockerfile=i["dockerfile"],
                description=i["description"],
                overview_lines=tuple(i["overview"]),
            )
            for i in data["images"]
        ),
    )


def load(path: Path = FILE) -> Images:
    return parse(path.read_text())

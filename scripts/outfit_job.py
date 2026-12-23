#!/usr/bin/env python3
"""Record a reviewed image per segment and assemble the fixed video template."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


ASSETS = Path(__file__).resolve().parents[1] / "assets"
TEMPLATE = ASSETS / "video-prompt.txt"
SOURCE = ASSETS / "彩色母片-无音轨.mp4"
SOURCE_SHA256 = "e4f0ebda063cbe6b129fd6ab9e50df37c0aac4b96c7a2867fbdf97de1e84c00d"
LOOK_LABELS = ("第一套造型图", "第二套造型图", "第三套造型图", "第四套造型图", "第五套造型图")
SOURCE_LABEL = "彩色母片"
LOOK_LINE = re.compile(
    r"^(第 ([1-5]) 段（[^）\n]+）：参考 \{\{([^{}\n]+)\}\} 。)([^\n]+)$",
    re.MULTILINE,
)
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def digest(path):
    with path.open("rb") as file:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def write_state(path, looks):
    data = json.dumps({"looks": looks}, ensure_ascii=False, indent=2) + "\n"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temp_path = Path(file.name)
        file.write(data)
    temp_path.replace(path)


def check_image(look):
    image = Path(look["image"])
    if digest(image) != look["sha256"]:
        raise ValueError(f"造型图片已变动，请重新展示并确认：{image}")


def render(looks):
    pending = [str(i) for i, look in enumerate(looks, 1) if not look or not look["approved"]]
    if pending:
        raise ValueError(f"还需确认第 {'、'.join(pending)} 套")

    if digest(SOURCE) != SOURCE_SHA256:
        raise ValueError("固定彩色母片与随 Skill 保存的已验证版本不同")

    template = TEMPLATE.read_text(encoding="utf-8")
    actual_labels = [(int(match[2]), match[3]) for match in LOOK_LINE.finditer(template)]
    if actual_labels != list(enumerate(LOOK_LABELS, 1)):
        raise ValueError("模板的段落与造型素材标签不一致")

    references = {SOURCE_LABEL: str(SOURCE)}
    for label, look in zip(LOOK_LABELS, looks):
        check_image(look)
        references[label] = look["image"]
    if set(re.findall(r"\{\{([^{}]+)\}\}", template)) != references.keys():
        raise ValueError("成片提示词中的素材标签与实际文件不一致")

    prompt = LOOK_LINE.sub(lambda match: match[1] + looks[int(match[2]) - 1]["description"], template)
    return {
        "prompt": prompt,
        "references": references,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path, help="本次制作工作目录")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("init", help="创建本次制作的记录")
    stage = subcommands.add_parser("stage", help="记录当前待确认的图片和图上实际造型")
    stage.add_argument("segment", type=int, choices=range(1, 6))
    stage.add_argument("image", type=Path)
    stage.add_argument("description")
    approve = subcommands.add_parser("approve", help="记录用户对当前版本的明确确认")
    approve.add_argument("segment", type=int, choices=range(1, 6))
    subcommands.add_parser("render", help="生成最终提示词与六项素材绑定 JSON")
    args = parser.parse_args()
    state = args.job / "outfits.json"

    try:
        if args.command == "init":
            args.job.mkdir(parents=True, exist_ok=True)
            if state.exists():
                raise ValueError(f"已存在制作记录：{state}")
            write_state(state, [None] * len(LOOK_LABELS))
            return

        looks = json.loads(state.read_text(encoding="utf-8"))["looks"]
        if args.command == "render":
            print(json.dumps(render(looks), ensure_ascii=False, indent=2))
            return

        index = args.segment - 1
        if any(not look or not look["approved"] for look in looks[:index]):
            raise ValueError("请先确认前面的造型")

        if args.command == "stage":
            description = args.description.strip()
            if not description or len(description.splitlines()) != 1 or "{{" in description or "}}" in description:
                raise ValueError("造型描述应是一行实物描述，不含素材引用标签")
            image = args.image.resolve(strict=True)
            if image.suffix.lower() not in IMAGE_EXTENSIONS or not image.is_file() or not image.stat().st_size:
                raise ValueError(f"请选择一张 PNG、JPEG 或 WebP 参考图：{image}")
            looks[index] = {
                "image": str(image),
                "sha256": digest(image),
                "description": description,
                "approved": False,
            }
        else:
            look = looks[index]
            if look is None:
                raise ValueError(f"第 {args.segment} 套还没有待确认图片")
            check_image(look)
            look["approved"] = True

        write_state(state, looks)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()

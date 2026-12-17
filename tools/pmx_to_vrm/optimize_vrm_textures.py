#!/usr/bin/env python3
"""在不改变 VRM 骨骼/表情/网格数据的前提下压缩 GLB 内嵌颜色贴图。

策略（桌面宠物近无损档）：
- 仅处理 baseColor/emissive 等颜色图像；法线、AO、金属粗糙度等数据图保持原字节。
- 材质需要透明且图像确实含半透明像素时保留 PNG；其余颜色图转高质量 JPEG。
- 超过 max-size 的贴图等比缩小；不放大。
- 重编码后没有明显变小则保留原图，避免无意义二次有损压缩。
- 重建 GLB BIN chunk 和 bufferView 偏移；不依赖外部纹理文件。
"""

from __future__ import annotations

import argparse
import io
import json
import struct
from pathlib import Path
from typing import Any

from PIL import Image

GLB_MAGIC = 0x46546C67
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
ALPHA_MODES = {"BLEND", "MASK"}


def read_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    data = path.read_bytes()
    magic, version, total = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC or version != 2:
        raise ValueError("不是 GLB2/VRM1 文件")
    offset = 12
    gltf: dict[str, Any] | None = None
    bin_chunk = b""
    while offset < len(data):
        length, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        chunk = data[offset : offset + length]
        offset += length
        if chunk_type == JSON_CHUNK:
            gltf = json.loads(chunk.decode("utf-8"))
        elif chunk_type == BIN_CHUNK:
            bin_chunk = chunk
    if gltf is None:
        raise ValueError("GLB 缺少 JSON chunk")
    return gltf, bin_chunk


def write_glb(path: Path, gltf: dict[str, Any], bin_chunk: bytes) -> None:
    json_bytes = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    json_pad = (-len(json_bytes)) % 4
    json_bytes += b" " * json_pad
    bin_pad = (-len(bin_chunk)) % 4
    bin_chunk += b"\0" * bin_pad
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
    out = bytearray()
    out += struct.pack("<III", GLB_MAGIC, 2, total)
    out += struct.pack("<II", len(json_bytes), JSON_CHUNK)
    out += json_bytes
    out += struct.pack("<II", len(bin_chunk), BIN_CHUNK)
    out += bin_chunk
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


def image_has_alpha(image: Image.Image) -> bool:
    if image.mode in ("RGBA", "LA"):
        alpha = image.getchannel("A")
        lo, hi = alpha.getextrema()
        return lo < 250
    if image.mode == "P":
        if "transparency" in image.info:
            rgba = image.convert("RGBA")
            return image_has_alpha(rgba)
    return False


def collect_image_usage(gltf: dict[str, Any]) -> tuple[set[int], set[int], set[int]]:
    """返回颜色 bufferView、需要 alpha 的 bufferView、数据贴图 bufferView。"""
    color_views: set[int] = set()
    alpha_views: set[int] = set()
    data_views: set[int] = set()

    textures = gltf.get("textures", [])
    images = gltf.get("images", [])

    def source_view(texture_index: int | None) -> int | None:
        if texture_index is None or texture_index < 0 or texture_index >= len(textures):
            return None
        source = textures[texture_index].get("source")
        if source is None or source >= len(images):
            return None
        return images[source].get("bufferView")

    for material in gltf.get("materials", []):
        alpha_required = str(material.get("alphaMode", "OPAQUE")).upper() in ALPHA_MODES
        pbr = material.get("pbrMetallicRoughness", {})

        base_bv = source_view((pbr.get("baseColorTexture") or {}).get("index"))
        if base_bv is not None:
            color_views.add(base_bv)
            if alpha_required:
                alpha_views.add(base_bv)

        emissive_bv = source_view((material.get("emissiveTexture") or {}).get("index"))
        if emissive_bv is not None:
            color_views.add(emissive_bv)

        for key in ("normalTexture", "occlusionTexture"):
            bv = source_view((material.get(key) or {}).get("index"))
            if bv is not None:
                data_views.add(bv)
        mr_bv = source_view((pbr.get("metallicRoughnessTexture") or {}).get("index"))
        if mr_bv is not None:
            data_views.add(mr_bv)

    return color_views, alpha_views, data_views


def optimize_image_bytes(
    raw: bytes,
    buffer_view: int,
    color_views: set[int],
    alpha_views: set[int],
    data_views: set[int],
    max_size: int,
    jpeg_quality: int,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "bufferView": buffer_view,
        "oldBytes": len(raw),
        "action": "kept",
    }

    # 未知用途或数据贴图不重编码，避免破坏通道数据和 VRM 扩展引用。
    if buffer_view in data_views or buffer_view not in color_views:
        result["reason"] = "data_or_non_color_texture"
        return {"bytes": raw, "mimeType": None, "meta": result}

    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        original_format = image.format
        width, height = image.size
        result["oldWidth"] = width
        result["oldHeight"] = height
        has_alpha = image_has_alpha(image)
        needs_alpha_png = buffer_view in alpha_views and has_alpha

        if max(width, height) > max_size:
            scale = max_size / max(width, height)
            new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            image = image.convert("RGBA" if needs_alpha_png else "RGB")
            image = image.resize(new_size, Image.Resampling.LANCZOS)
            result["resizedTo"] = list(new_size)
        elif needs_alpha_png:
            image = image.convert("RGBA")
        else:
            image = image.convert("RGB")

        output = io.BytesIO()
        if needs_alpha_png:
            image.save(output, format="PNG", optimize=True, compress_level=9)
            new_mime = "image/png"
        else:
            image.save(
                output,
                format="JPEG",
                quality=jpeg_quality,
                optimize=True,
                progressive=True,
                subsampling=2,
            )
            new_mime = "image/jpeg"
        new_bytes = output.getvalue()

    result["newBytes"] = len(new_bytes)
    result["newMimeType"] = new_mime
    result["alpha"] = has_alpha
    result["savedRatio"] = round(1 - len(new_bytes) / len(raw), 4)

    # 没有缩小至少 2% 时保留原编码；但发生降分辨率时仍采用新图。
    resized = "resizedTo" in result
    if not resized and len(new_bytes) >= len(raw) * 0.98:
        result["action"] = "kept_no_gain"
        result["newBytes"] = len(raw)
        return {"bytes": raw, "mimeType": None, "meta": result}

    result["action"] = "resized" if resized else "reencoded"
    if original_format:
        result["oldFormat"] = original_format
    return {"bytes": new_bytes, "mimeType": new_mime, "meta": result}


def rebuild_bin(gltf: dict[str, Any], old_bin: bytes, replacements: dict[int, bytes]) -> bytes:
    buffer_views = gltf.get("bufferViews", [])
    new_chunks: list[bytes] = []
    offset = 0

    for index, view in enumerate(buffer_views):
        if index in replacements:
            payload = replacements[index]
        else:
            start = int(view.get("byteOffset", 0))
            length = int(view["byteLength"])
            payload = old_bin[start : start + length]

        padding = (-len(payload)) % 4
        new_chunks.append(payload)
        new_chunks.append(b"\0" * padding)
        view["byteOffset"] = offset
        view["byteLength"] = len(payload)
        offset += len(payload) + padding

    buffers = gltf.get("buffers", [])
    if len(buffers) != 1 or "uri" in buffers[0]:
        raise ValueError("仅支持单 BIN chunk 的 GLB")
    buffers[0]["byteLength"] = offset
    return b"".join(new_chunks)


def optimize_vrm(input_path: Path, output_path: Path, max_size: int, quality: int) -> dict[str, Any]:
    gltf, old_bin = read_glb(input_path)
    color_views, alpha_views, data_views = collect_image_usage(gltf)
    replacements: dict[int, bytes] = {}
    image_reports: list[dict[str, Any]] = []

    for image_index, image in enumerate(gltf.get("images", [])):
        bv = image.get("bufferView")
        if bv is None:
            image_reports.append({"image": image_index, "action": "skipped_external_uri"})
            continue
        bv = int(bv)
        view = gltf["bufferViews"][bv]
        start = int(view.get("byteOffset", 0))
        length = int(view["byteLength"])
        raw = old_bin[start : start + length]
        optimized = optimize_image_bytes(
            raw, bv, color_views, alpha_views, data_views, max_size, quality
        )
        image_reports.append({"image": image_index, "name": image.get("name", ""), **optimized["meta"]})
        if optimized["mimeType"]:
            replacements[bv] = optimized["bytes"]
            image["mimeType"] = optimized["mimeType"]

    new_bin = rebuild_bin(gltf, old_bin, replacements)
    write_glb(output_path, gltf, new_bin)

    report = {
        "input": str(input_path),
        "output": str(output_path),
        "oldBytes": input_path.stat().st_size,
        "newBytes": output_path.stat().st_size,
        "savedBytes": input_path.stat().st_size - output_path.stat().st_size,
        "savedRatio": round(1 - output_path.stat().st_size / input_path.stat().st_size, 4),
        "maxTextureSize": max_size,
        "jpegQuality": quality,
        "images": image_reports,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--max-size", type=int, default=2048)
    parser.add_argument("--jpeg-quality", type=int, default=92)
    parser.add_argument("--report")
    args = parser.parse_args()

    report = optimize_vrm(Path(args.input), Path(args.output), args.max_size, args.jpeg_quality)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(text, encoding="utf-8")
    print(
        f"oldMB={report['oldBytes'] / 1048576:.2f} "
        f"newMB={report['newBytes'] / 1048576:.2f} "
        f"saved={report['savedRatio'] * 100:.1f}%"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

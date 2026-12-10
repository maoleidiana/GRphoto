#!/usr/bin/env python3
"""
PackCraft / 100bcards 本地摄影集批量压缩 & EXIF 提取脚本（macOS 零依赖并行版）

功能：
1. 只读扫描你的原图目录（绝不修改任何原图），支持递归子文件夹（子文件夹名自动记录为 series）。
2. 自动去重 RAW+JPG（同目录同名同时存在 .JPG 和 .DNG 时优先用 .JPG 保留理光直出色彩）。
3. 压缩前先从原图提取完整 EXIF（相机、镜头、焦段/等效35mm、光圈、快门、ISO、曝光补偿、拍摄时间、GPS、XMP星标）。
4. 自动修正竖图 EXIF 旋转 + 转标准 sRGB 色彩空间（防止 P3/AdobeRGB 偏色）。
5. 利用 macOS sips + cwebp 多核并行生成：
   - thumb/  (长边 480px, WebP q=80)  —— 图鉴千张网格丝滑加载
   - card/   (长边 1440px, WebP q=86) —— 撕包出卡与详情高清展示
   - full/   (可选 --with-full, 长边 2400px, WebP q=90) —— 全屏放大数毛
6. 支持断点续跑（增量跳过已处理照片）并输出 photos.json 清单。

用法示例：
  python3 compress_photos.py "/你的照片目录"
  python3 compress_photos.py "/你的照片目录" -o "/输出目录" --with-full
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

SRGB_PROFILE = "/System/Library/ColorSync/Profiles/sRGB Profile.icc"
CWEBP_CANDIDATES = ["/opt/homebrew/bin/cwebp", "/usr/local/bin/cwebp", "cwebp"]

JPG_EXTS = {".jpg", ".jpeg"}
STD_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp"}
RAW_EXTS = {".dng", ".arw", ".raf", ".cr2", ".cr3", ".nef", ".orf", ".rw2"}
ALL_EXTS = STD_EXTS | RAW_EXTS

TIER_FOLDER_MAP = {"n": 0, "r": 1, "sr": 2, "ssr": 3, "ur": 4}


def find_cwebp():
    for cand in CWEBP_CANDIDATES:
        found = shutil.which(cand) if os.sep not in cand else (cand if os.path.isfile(cand) else None)
        if found:
            return found
    raise RuntimeError("未找到 cwebp，请先运行 brew install webp")


# ============================================================
# Pure-Python EXIF + XMP Rating Reader (Zero Dependencies)
# ============================================================

def read_exif_and_xmp(path: Path) -> dict:
    ext = path.suffix.lower()
    info = {
        "camera": "",
        "lens": "",
        "focal": "",
        "focal35": "",
        "aperture": "",
        "shutter": "",
        "iso": "",
        "ev": "",
        "date": "",
        "time": "",
        "datetime": "",
        "orientation": 1,
        "rating": 0,
        "gps": None,
    }
    try:
        with open(path, "rb") as f:
            head = f.read(256 * 1024)
    except OSError:
        return info

    # Extract XMP rating if present anywhere in header
    m_rating = re.search(rb'xmp:Rating\s*=\s*["\'](\d)["\']', head) or re.search(
        rb'<xmp:Rating>\s*(\d)\s*</xmp:Rating>', head
    )
    if m_rating:
        try:
            info["rating"] = max(0, min(5, int(m_rating.group(1))))
        except ValueError:
            pass

    if ext in JPG_EXTS and len(head) > 12 and head[:2] == b"\xff\xd8":
        _parse_jpeg_exif(head, info)
    elif ext in {".tif", ".tiff", ".dng"} and len(head) > 16:
        if head[:2] in (b"II", b"MM"):
            _parse_tiff(head, 0, info)

    return info


def _parse_jpeg_exif(buf: bytes, info: dict):
    pos = 2
    n = len(buf)
    while pos + 4 < n:
        if buf[pos] != 0xFF:
            break
        while pos < n and buf[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = buf[pos]
        pos += 1
        if marker in (0xD9, 0xDA):  # EOI / SOS
            break
        if pos + 2 > n:
            break
        seg_len = struct.unpack(">H", buf[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            break
        if marker == 0xE1 and buf[pos + 2 : pos + 8] == b"Exif\x00\x00":
            _parse_tiff(buf, pos + 8, info)
            break
        pos += seg_len


def _parse_tiff(buf: bytes, tiff_start: int, info: dict):
    if tiff_start + 8 > len(buf):
        return
    endian = buf[tiff_start : tiff_start + 2]
    if endian == b"II":
        bo = "<"
    elif endian == b"MM":
        bo = ">"
    else:
        return

    ifd0_off = struct.unpack(bo + "I", buf[tiff_start + 4 : tiff_start + 8])[0]
    ifd0 = _read_ifd(buf, tiff_start, tiff_start + ifd0_off, bo)

    exif_ifd = {}
    if 0x8769 in ifd0 and isinstance(ifd0[0x8769], int):
        exif_ifd = _read_ifd(buf, tiff_start, tiff_start + ifd0[0x8769], bo)

    gps_ifd = {}
    if 0x8825 in ifd0 and isinstance(ifd0[0x8825], int):
        gps_ifd = _read_ifd(buf, tiff_start, tiff_start + ifd0[0x8825], bo)

    make = _clean_str(ifd0.get(0x010F))
    model = _clean_str(ifd0.get(0x0110))
    if model:
        # Clean common Ricoh naming e.g. "RICOH IMAGING COMPANY, LTD." + "RICOH GR III"
        if make and not model.lower().startswith(make.split()[0].lower()):
            camera = f"{make.split()[0]} {model}"
        else:
            camera = model
    else:
        camera = make
    info["camera"] = camera

    orient = ifd0.get(0x0112)
    if isinstance(orient, int) and 1 <= orient <= 8:
        info["orientation"] = orient

    # Microsoft / Windows / some tools write rating in tag 0x4746
    if not info["rating"] and isinstance(ifd0.get(0x4746), int):
        info["rating"] = max(0, min(5, ifd0[0x4746]))

    info["lens"] = _clean_str(exif_ifd.get(0xA434))

    fnum = exif_ifd.get(0x829D)
    if isinstance(fnum, (int, float)) and fnum > 0:
        info["aperture"] = f"f/{fnum:g}" if abs(fnum - round(fnum, 1)) < 1e-4 else f"f/{fnum:.1f}"

    exp = exif_ifd.get(0x829A)
    if isinstance(exp, (int, float)) and exp > 0:
        if exp >= 1:
            info["shutter"] = f"{exp:.1f}s".rstrip("0").rstrip(".") + "s" if "." in f"{exp:.1f}" else f"{int(exp)}s"
            info["shutter"] = f"{round(exp, 1):g}s"
        else:
            denom = max(1, round(1.0 / exp))
            info["shutter"] = f"1/{denom}s"

    iso_val = exif_ifd.get(0x8827)
    if isinstance(iso_val, list) and iso_val:
        iso_val = iso_val[0]
    if isinstance(iso_val, int) and iso_val > 0:
        info["iso"] = str(iso_val)

    focal = exif_ifd.get(0x920A)
    if isinstance(focal, (int, float)) and focal > 0:
        info["focal"] = f"{round(focal, 1):g}mm"

    focal35 = exif_ifd.get(0xA405)
    if isinstance(focal35, (int, float)) and focal35 > 0:
        info["focal35"] = f"{int(round(focal35))}mm"
    elif "GR IIIx" in camera:
        info["focal35"] = "40mm"
    elif "GR III" in camera or "GR II" in camera or "GR " in camera:
        info["focal35"] = "28mm"

    ev = exif_ifd.get(0x9204)
    if isinstance(ev, (int, float)):
        ev_r = round(ev, 1)
        if abs(ev_r) < 0.05:
            info["ev"] = "0 EV"
        else:
            info["ev"] = f"{ev_r:+.1f} EV"

    dt = _clean_str(exif_ifd.get(0x9003) or exif_ifd.get(0x9004) or ifd0.get(0x0132))
    m_dt = re.match(r"^(\d{4}):(\d{2}):(\d{2})\s+(\d{2}):(\d{2}):(\d{2})", dt)
    if m_dt:
        y, mo, d, hh, mm, ss = m_dt.groups()
        info["date"] = f"{y}-{mo}-{d}"
        info["time"] = f"{hh}:{mm}:{ss}"
        info["datetime"] = f"{y}-{mo}-{d} {hh}:{mm}:{ss}"

    # GPS
    lat = _gps_to_deg(gps_ifd.get(0x0002), _clean_str(gps_ifd.get(0x0001)))
    lng = _gps_to_deg(gps_ifd.get(0x0004), _clean_str(gps_ifd.get(0x0003)))
    if lat is not None and lng is not None:
        info["gps"] = {"lat": round(lat, 6), "lng": round(lng, 6)}


def _read_ifd(buf: bytes, tiff_start: int, dir_start: int, bo: str) -> dict:
    out = {}
    if dir_start < 0 or dir_start + 2 > len(buf):
        return out
    count = struct.unpack(bo + "H", buf[dir_start : dir_start + 2])[0]
    for i in range(min(count, 256)):
        ent = dir_start + 2 + i * 12
        if ent + 12 > len(buf):
            break
        tag, typ, cnt = struct.unpack(bo + "HHI", buf[ent : ent + 8])
        val = _read_tag_val(buf, tiff_start, typ, cnt, ent + 8, bo)
        if val is not None:
            out[tag] = val
    return out


def _read_tag_val(buf: bytes, tiff_start: int, typ: int, cnt: int, val_off: int, bo: str):
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 9: 4, 10: 8}
    sz = sizes.get(typ)
    if not sz or cnt == 0 or cnt > 4096:
        return None
    total = sz * cnt
    if total <= 4:
        pos = val_off
    else:
        rel = struct.unpack(bo + "I", buf[val_off : val_off + 4])[0]
        pos = tiff_start + rel
    if pos < 0 or pos + total > len(buf):
        return None

    chunk = buf[pos : pos + total]
    if typ == 2:
        return chunk.split(b"\x00", 1)[0].decode("utf-8", errors="ignore")
    if typ == 3:
        vals = list(struct.unpack(f"{bo}{cnt}H", chunk))
        return vals[0] if cnt == 1 else vals
    if typ == 4:
        vals = list(struct.unpack(f"{bo}{cnt}I", chunk))
        return vals[0] if cnt == 1 else vals
    if typ == 5:
        vals = []
        for i in range(cnt):
            num, den = struct.unpack(bo + "II", chunk[i * 8 : (i + 1) * 8])
            vals.append(num / den if den else 0.0)
        return vals[0] if cnt == 1 else vals
    if typ == 9:
        vals = list(struct.unpack(f"{bo}{cnt}i", chunk))
        return vals[0] if cnt == 1 else vals
    if typ == 10:
        vals = []
        for i in range(cnt):
            num, den = struct.unpack(bo + "ii", chunk[i * 8 : (i + 1) * 8])
            vals.append(num / den if den else 0.0)
        return vals[0] if cnt == 1 else vals
    return None


def _gps_to_deg(vals, ref):
    if not isinstance(vals, list) or len(vals) < 3:
        return None
    deg = vals[0] + vals[1] / 60.0 + vals[2] / 3600.0
    if ref in ("S", "W"):
        deg = -deg
    return deg


def _clean_str(v) -> str:
    return v.strip() if isinstance(v, str) else ""


# ============================================================
# Discovery & RAW+JPG Deduplication
# ============================================================

def discover_photos(source_dir: Path) -> tuple[list[Path], int]:
    """Scan source_dir recursively, prefer JPG over same-stem RAW in same folder."""
    by_folder = {}
    for root, dirs, files in os.walk(source_dir):
        # Skip hidden folders like .Trashes, @eaDir, __MACOSX
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".") and d != "__MACOSX"]
        for fn in sorted(files):
            if fn.startswith(".") or fn.startswith("._"):
                continue
            p = Path(root) / fn
            ext = p.suffix.lower()
            if ext not in ALL_EXTS:
                continue
            key = (root, p.stem.lower())
            by_folder.setdefault(key, []).append(p)

    selected = []
    skipped_raw = 0
    for _, paths in by_folder.items():
        if len(paths) == 1:
            selected.append(paths[0])
            continue
        # Prefer JPG/JPEG > other standard formats > RAW
        jpgs = [p for p in paths if p.suffix.lower() in JPG_EXTS]
        stds = [p for p in paths if p.suffix.lower() in STD_EXTS]
        if jpgs:
            selected.append(jpgs[0])
            skipped_raw += len(paths) - 1
        elif stds:
            selected.append(stds[0])
            skipped_raw += len(paths) - 1
        else:
            selected.append(paths[0])

    selected.sort()
    return selected, skipped_raw


# ============================================================
# Image Compression Worker (sips + cwebp)
# ============================================================

def orientation_sips_flags(orient: int) -> list[str]:
    if orient == 2:
        return ["-f", "horizontal"]
    if orient == 3:
        return ["-r", "180"]
    if orient == 4:
        return ["-f", "vertical"]
    if orient == 5:
        return ["-r", "90", "-f", "horizontal"]
    if orient == 6:
        return ["-r", "90"]
    if orient == 7:
        return ["-r", "270", "-f", "horizontal"]
    if orient == 8:
        return ["-r", "270"]
    return []


def read_dimensions_sips(img_path: Path) -> tuple[int, int]:
    out = subprocess.check_output(
        ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(img_path)],
        stderr=subprocess.DEVNULL,
        text=True,
    )
    w = h = 0
    for line in out.splitlines():
        if "pixelWidth:" in line:
            w = int(line.split(":")[-1].strip())
        elif "pixelHeight:" in line:
            h = int(line.split(":")[-1].strip())
    return w, h


def make_webp(
    src_path: Path,
    dst_webp: Path,
    max_edge: int,
    quality: int,
    orient: int,
    cwebp_bin: str,
    sharp_yuv: bool,
    tmp_dir: Path,
    src_max_edge: int = 0,
) -> tuple[int, int, int]:
    """Resize (downscale only) + orient + sRGB convert via sips -> encode WebP via cwebp."""
    tmp_png = tmp_dir / f"{dst_webp.stem}_{max_edge}.png"
    sips_cmd = ["sips"]
    if not src_max_edge or src_max_edge > max_edge:
        sips_cmd += ["-Z", str(max_edge)]
    sips_cmd += orientation_sips_flags(orient)
    if os.path.isfile(SRGB_PROFILE):
        sips_cmd += ["--matchTo", SRGB_PROFILE]
    sips_cmd += ["-s", "format", "png", str(src_path), "--out", str(tmp_png)]

    subprocess.run(sips_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    w, h = read_dimensions_sips(tmp_png)

    cwebp_cmd = [
        cwebp_bin,
        "-q",
        str(quality),
        "-m",
        "4",
        "-mt",
        "-metadata",
        "none",
        "-quiet",
    ]
    if sharp_yuv:
        cwebp_cmd.append("-sharp_yuv")
    cwebp_cmd += [str(tmp_png), "-o", str(dst_webp)]

    subprocess.run(cwebp_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        tmp_png.unlink()
    except OSError:
        pass
    return w, h, dst_webp.stat().st_size


def file_fingerprint(path: Path, rel_str: str) -> str:
    st = path.stat()
    raw = f"{rel_str}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:12]


def process_one(
    idx: int,
    src_path: Path,
    source_root: Path,
    out_root: Path,
    cwebp_bin: str,
    args,
    prev_by_fp: dict,
) -> dict:
    rel = src_path.relative_to(source_root)
    rel_str = str(rel).replace("\\", "/")
    fp = file_fingerprint(src_path, rel_str)
    photo_id = f"p_{fp}"

    thumb_rel = f"thumb/{photo_id}.webp"
    card_rel = f"card/{photo_id}.webp"
    full_rel = f"full/{photo_id}.webp" if args.with_full else ""

    thumb_path = out_root / thumb_rel
    card_path = out_root / card_rel
    full_path = (out_root / full_rel) if full_rel else None

    orig_bytes = src_path.stat().st_size

    # Incremental skip if unchanged and outputs already exist
    if (
        not args.force
        and fp in prev_by_fp
        and thumb_path.is_file()
        and card_path.is_file()
        and (not full_path or full_path.is_file())
    ):
        rec = dict(prev_by_fp[fp])
        rec["skipped"] = True
        return rec

    exif = read_exif_and_xmp(src_path)
    orient = exif.get("orientation", 1)

    # Detect folder / series / optional tier from subfolder name
    parts = rel.parts[:-1]
    folder_series = parts[-1] if parts else ""
    tier_hint = None
    for part in parts:
        low = part.strip().lower()
        if low in TIER_FOLDER_MAP:
            tier_hint = TIER_FOLDER_MAP[low]

    orig_w, orig_h = read_dimensions_sips(src_path)
    src_max_edge = max(orig_w, orig_h)

    with tempfile.TemporaryDirectory(prefix="pc_") as td:
        td_path = Path(td)
        card_w, card_h, card_bytes = make_webp(
            src_path, card_path, args.card_size, args.card_quality, orient, cwebp_bin, True, td_path, src_max_edge
        )
        _, _, thumb_bytes = make_webp(
            src_path, thumb_path, args.thumb_size, args.thumb_quality, orient, cwebp_bin, False, td_path, src_max_edge
        )
        full_bytes = 0
        if full_path:
            _, _, full_bytes = make_webp(
                src_path, full_path, args.full_size, args.full_quality, orient, cwebp_bin, True, td_path, src_max_edge
            )

    if card_w > card_h * 1.05:
        aspect = "landscape"
    elif card_h > card_w * 1.05:
        aspect = "portrait"
    else:
        aspect = "square"

    # Fallback date from file mtime if EXIF lacks date
    date_str = exif["date"]
    time_str = exif["time"]
    if not date_str:
        lt = time.localtime(src_path.stat().st_mtime)
        date_str = time.strftime("%Y-%m-%d", lt)
        time_str = time.strftime("%H:%M:%S", lt)

    rec = {
        "id": photo_id,
        "fp": fp,
        "filename": src_path.name,
        "sourceRel": rel_str,
        "series": folder_series,
        "title": src_path.stem,
        "tier": tier_hint if tier_hint is not None else (max(0, exif["rating"] - 1) if exif["rating"] > 0 else None),
        "rating": exif["rating"],
        "width": card_w,
        "height": card_h,
        "aspect": aspect,
        "thumb": thumb_rel,
        "card": card_rel,
        "full": full_rel,
        "origBytes": orig_bytes,
        "thumbBytes": thumb_bytes,
        "cardBytes": card_bytes,
        "fullBytes": full_bytes,
        "exif": {
            "camera": exif["camera"],
            "lens": exif["lens"],
            "focal": exif["focal"],
            "focal35": exif["focal35"],
            "aperture": exif["aperture"],
            "shutter": exif["shutter"],
            "iso": exif["iso"],
            "ev": exif["ev"],
            "date": date_str,
            "time": time_str,
            "gps": exif["gps"],
        },
        "skipped": False,
    }
    return rec


def fmt_mb(n_bytes: int) -> str:
    if n_bytes >= 1024 * 1024 * 1024:
        return f"{n_bytes / (1024 ** 3):.2f} GB"
    return f"{n_bytes / (1024 ** 2):.1f} MB"


def main():
    parser = argparse.ArgumentParser(
        description="理光 GR / 摄影集本地并行压缩与 EXIF 提取脚本（生成 thumb + card WebP + photos.json）"
    )
    parser.add_argument("source", help="原始照片目录路径（只读，绝不改动原图）")
    parser.add_argument(
        "-o",
        "--out",
        default="/Users/dingyumo/.gemini/antigravity/scratch/100bcards/photos_pack",
        help="输出目录（默认：100bcards/photos_pack）",
    )
    parser.add_argument("--card-size", type=int, default=1440, help="卡面图长边像素（默认 1440）")
    parser.add_argument("--card-quality", type=int, default=86, help="卡面图 WebP 质量（默认 86）")
    parser.add_argument("--thumb-size", type=int, default=480, help="缩略图长边像素（默认 480）")
    parser.add_argument("--thumb-quality", type=int, default=80, help="缩略图 WebP 质量（默认 80）")
    parser.add_argument("--with-full", action="store_true", help="额外生成全屏放大高清档（长边 2400px）")
    parser.add_argument("--full-size", type=int, default=2400, help="全屏大图长边像素（默认 2400）")
    parser.add_argument("--full-quality", type=int, default=90, help="全屏大图 WebP 质量（默认 90）")
    parser.add_argument(
        "-j",
        "--workers",
        type=int,
        default=max(2, min(12, (os.cpu_count() or 4) - 2)),
        help="并行线程数（默认自动适配 CPU 核心数）",
    )
    parser.add_argument("--force", action="store_true", help="强制重新压缩所有照片（忽略断点缓存）")
    args = parser.parse_args()

    source_root = Path(args.source).expanduser().resolve()
    out_root = Path(args.out).expanduser().resolve()
    if not source_root.is_dir():
        print(f"错误：找不到原图目录 {source_root}", file=sys.stderr)
        sys.exit(1)

    cwebp_bin = find_cwebp()
    (out_root / "thumb").mkdir(parents=True, exist_ok=True)
    (out_root / "card").mkdir(parents=True, exist_ok=True)
    if args.with_full:
        (out_root / "full").mkdir(parents=True, exist_ok=True)

    manifest_path = out_root / "photos.json"
    prev_by_fp = {}
    if manifest_path.is_file() and not args.force:
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            for item in old.get("photos", []):
                if item.get("fp"):
                    prev_by_fp[item["fp"]] = item
        except Exception:
            pass

    print(f"📂 正在扫描原图目录：{source_root}")
    photos, skipped_raw = discover_photos(source_root)
    total = len(photos)
    if total == 0:
        print("未找到任何照片文件。")
        sys.exit(0)

    print(
        f"📸 找到 {total} 张独立照片"
        + (f"（已自动跳过 {skipped_raw} 个与 JPG 同名的 RAW 重复文件）" if skipped_raw else "")
    )
    print(f"⚙️  输出目录：{out_root}")
    print(f"🚀 启动 {args.workers} 线程并行压缩（card={args.card_size}px q={args.card_quality}, thumb={args.thumb_size}px q={args.thumb_quality}" + (f", full={args.full_size}px" if args.with_full else "") + "）...\n")

    t0 = time.time()
    results = []
    errors = []
    done = 0
    reused = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {
            pool.submit(process_one, i, p, source_root, out_root, cwebp_bin, args, prev_by_fp): p
            for i, p in enumerate(photos)
        }
        for fut in concurrent.futures.as_completed(futs):
            src_p = futs[fut]
            done += 1
            try:
                rec = fut.result()
                if rec.pop("skipped", False):
                    reused += 1
                results.append(rec)
            except Exception as e:
                errors.append({"file": str(src_p), "error": str(e)})

            if done % 10 == 0 or done == total:
                elapsed = max(0.01, time.time() - t0)
                rate = done / elapsed
                eta = (total - done) / rate if rate > 0 else 0
                pct = (done / total) * 100
                sys.stdout.write(
                    f"\r进度: [{done:4d}/{total}] {pct:5.1f}% | {rate:5.1f} 张/秒 | 预计剩余 {int(eta):3d}s | 失败 {len(errors)}"
                )
                sys.stdout.flush()

    print("\n")

    # Sort chronologically by EXIF date+time, then filename
    results.sort(key=lambda r: (r["exif"].get("date", ""), r["exif"].get("time", ""), r["filename"]))
    for i, rec in enumerate(results, 1):
        rec["serial"] = f"{i:05d}"

    total_orig = sum(r["origBytes"] for r in results)
    total_card = sum(r["cardBytes"] for r in results)
    total_thumb = sum(r["thumbBytes"] for r in results)
    total_full = sum(r["fullBytes"] for r in results)
    total_out = total_card + total_thumb + total_full

    aspects = Counter(r["aspect"] for r in results)
    cameras = Counter(r["exif"]["camera"] or "未知器材" for r in results)
    years = Counter((r["exif"]["date"] or "未知")[:4] for r in results)

    manifest = {
        "version": 1,
        "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "count": len(results),
        "stats": {
            "origBytes": total_orig,
            "outBytes": total_out,
            "aspects": dict(aspects),
            "cameras": dict(cameras.most_common(10)),
            "years": dict(sorted(years.items())),
        },
        "photos": results,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    elapsed = time.time() - t0
    ratio = (total_orig / total_out) if total_out > 0 else 0
    print("=" * 56)
    print(f"✅ 全部完成！耗时 {elapsed:.1f} 秒（新压缩 {len(results) - reused} 张，缓存复用 {reused} 张，失败 {len(errors)} 张）")
    print(f"📦 体积对比：{fmt_mb(total_orig)}  →  {fmt_mb(total_out)}（缩小 {ratio:.1f} 倍！）")
    print(f"   - 卡面高清图 (card):  {fmt_mb(total_card)}")
    print(f"   - 图鉴缩略图 (thumb): {fmt_mb(total_thumb)}")
    if args.with_full:
        print(f"   - 全屏放大图 (full):  {fmt_mb(total_full)}")
    print(f"🖼️  画幅分布：横图 {aspects.get('landscape', 0)} 张 · 竖图 {aspects.get('portrait', 0)} 张 · 方图 {aspects.get('square', 0)} 张")
    print(f"📷 识别器材：{', '.join(f'{k}({v})' for k, v in cameras.most_common(5))}")
    print(f"📄 清单文件：{manifest_path}")
    print("=" * 56)

    if errors:
        err_path = out_root / "compress_errors.json"
        err_path.write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"⚠️  有 {len(errors)} 张处理失败，详情已写入 {err_path}")


if __name__ == "__main__":
    main()

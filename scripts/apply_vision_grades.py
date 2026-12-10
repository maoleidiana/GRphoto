#!/usr/bin/env python3
"""
Merge Apple Vision Neural Engine scores (vision_raw.json) into photos.json
Computes real 6-axis photography radar scores, Chinese scene tags, titles,
and global percentile tier grades (UR 3% / SSR 8% / SR 15% / R 28% / N 46%).
"""

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

LABEL_MAP = [
    ("sunset", "霞光日落", "低角度夕阳与晚霞染透天际的瞬间。"),
    ("sunrise", "晨曦日出", "破晓时分第一缕光线洒向地面的瞬间。"),
    ("twilight", "暮色微光", "昼夜交替之际克制而迷人的低照度氛围。"),
    ("night", "夜色光影", "暗夜街灯与阴影交织出的情绪画面。"),
    ("neon", "霓虹灯火", "城市夜色中极具张力的霓虹与高光散晕。"),
    ("street", "街头人文", "贴近日常脉搏的 28mm 街头纪实视角。"),
    ("cityscape", "城市天际", "建筑群与城市肌理构成的宏阔视觉。"),
    ("urban", "都市切片", "充满现代秩序与生活痕迹的城市角落。"),
    ("architecture", "建筑几何", "利落的建筑线条、结构与空间韵律。"),
    ("building", "建筑空间", "楼宇立面与光影切割出的几何层次。"),
    ("skyscraper", "摩天楼影", "仰望视角下的高耸结构与视觉压迫感。"),
    ("bridge", "桥梁纵深", "跨越空间的桥体结构与引导线构图。"),
    ("stairs", "阶梯线条", "层叠台阶形成的节奏感与纵深透视。"),
    ("window", "窗边光影", "透过玻璃与窗框切入的柔和光线与倒影。"),
    ("reflection", "镜像倒影", "水面或玻璃映射出的虚实对称世界。"),
    ("shadow", "光影斜角", "明暗对比强烈的硬光与拉长投影。"),
    ("silhouette", "逆光剪影", "大光比逆光下克制而有想象空间的轮廓。"),
    ("portrait", "人物神态", "定格人物情绪与瞬间神采的纪实画面。"),
    ("person", "行者入画", "画面中的人物点睛，赋予场景故事与尺度。"),
    ("people", "人间烟火", "人群互动与街头流动感交织的生活瞬间。"),
    ("crowd", "川流人群", "密集人潮中的视觉节奏与个体孤立感。"),
    ("cat", "偶遇猫咪", "街头转角偶遇的灵动小生灵。"),
    ("dog", "街头萌犬", "日常偶遇的温暖宠物瞬间。"),
    ("bird", "飞鸟掠影", "空中或枝头一闪而过的灵动剪影。"),
    ("animal", "偶遇生灵", "镜头捕捉到的自然生机瞬间。"),
    ("ocean", "蔚蓝海境", "开阔海面与海天相接的静谧呼吸感。"),
    ("sea", "海边气息", "咸湿海风与浪花拍岸的旅途记忆。"),
    ("beach", "海岸微光", "沙滩、潮汐与开阔地平线的极简氛围。"),
    ("water", "水波粼粼", "水面反光与流动质感带来的灵动层次。"),
    ("river", "河岸风景", "沿河漫步时偶遇的水岸线条与倒影。"),
    ("lake", "静谧湖面", "如镜湖水映照天空的宁静构图。"),
    ("mountain", "山河远景", "层峦叠嶂与远方山脊的宏大纵深。"),
    ("sky", "天光云影", "天空渐变与云层形态主导的通透情绪。"),
    ("cloud", "云海层次", "丰富云层纹理营造出的戏剧化天色。"),
    ("forest", "林间深处", "树木枝叶与林隙光束构成的静谧纵深。"),
    ("tree", "枝影婆娑", "树冠线条与叶片光影编织的自然纹理。"),
    ("flower", "花影细节", "细腻色彩与柔和焦外衬托的花卉瞬间。"),
    ("plant", "草木生机", "自然绿意与日常光线的克制碰撞。"),
    ("rain", "雨幕情绪", "雨滴、湿滑地面与柔焦反光叠加的氛围感。"),
    ("snow", "冬日雪境", "洁白高调与冷色调带来的极简诗意。"),
    ("fog", "雾气留白", "轻雾柔化远景后的空气透视与东方留白。"),
    ("train", "轨道行迹", "列车、铁轨与站台自带的电影叙事感。"),
    ("car", "车流光影", "行驶车辆与车灯勾勒出的都市动态。"),
    ("bicycle", "骑行剪影", "穿梭街巷的轻快节奏与松弛生活感。"),
    ("vehicle", "行旅交通", "旅途移动中的窗口与交通工具切片。"),
    ("coffee", "咖啡时光", "桌角光线与慢节奏日常的松弛定格。"),
    ("food", "烟火食光", "充满生活温度与色彩质感的餐桌记录。"),
    ("restaurant", "店角氛围", "温暖室内灯光与街边小店的烟火气。"),
    ("indoor", "室内微光", "克制室内光线勾勒出的静谧空间感。"),
    ("sign", "街头招牌", "霓虹文字与老式招牌构成的市井视觉。"),
    ("art", "展厅美学", "线条、材质与策展空间的视觉对话。"),
    ("road", "延伸长路", "极具纵深引导力的道路透视构图。"),
]

MOMENT_KEYS = {"person", "people", "portrait", "crowd", "cat", "dog", "bird", "animal", "bicycle", "train", "sunset", "sunrise", "reflection", "rain", "silhouette"}
MOOD_KEYS = {"night", "twilight", "sunset", "fog", "rain", "shadow", "silhouette", "neon", "reflection", "window", "ocean", "sea"}


def time_period(time_str: str) -> tuple[str, float]:
    m = re.match(r"^(\d{1,2}):(\d{2})", time_str or "")
    if not m:
        return "光影", 0.0
    hh = int(m.group(1))
    if hh < 5:
        return "深夜", 8.0
    if hh < 7:
        return "清晨", 10.0
    if hh < 11:
        return "晨间", 3.0
    if hh < 14:
        return "正午", 0.0
    if hh < 17:
        return "午后", 4.0
    if hh < 19:
        return "黄昏", 12.0
    if hh < 21:
        return "暮色", 11.0
    return "夜色", 8.0


def map_labels(raw_labels: list[str], is_mono: bool) -> list[dict]:
    found = []
    seen = set()
    if is_mono:
        found.append({"key": "mono", "name": "银盐黑白", "desc": "克制去色后的黑白高反差质感，聚焦结构与情绪。"})
        seen.add("银盐黑白")
    joined = " ".join(raw_labels)
    for key, cn, desc in LABEL_MAP:
        if key in seen:
            continue
        if any(key == lbl or key in lbl.split("_") for lbl in raw_labels) or key in joined:
            if cn not in seen:
                found.append({"key": key, "name": cn, "desc": desc})
                seen.add(cn)
        if len(found) >= 4:
            break
    return found


def percentile_map(values: list[float]) -> list[float]:
    n = len(values)
    if n <= 1:
        return [0.5] * n
    order = sorted(range(n), key=lambda i: values[i])
    pcts = [0.0] * n
    for rank, idx in enumerate(order):
        pcts[idx] = rank / (n - 1)
    return pcts


def pct_to_radar_score(pct: float) -> int:
    # Map 0..1 percentile to 100bcards radar curve (38..194)
    # Top 3% >= 168 (UR), Top 11% >= 134 (SSR), Top 26% >= 102 (SR), Top 54% >= 78 (R)
    if pct >= 0.97:
        return int(round(168 + ((pct - 0.97) / 0.03) * 26))
    if pct >= 0.89:
        return int(round(134 + ((pct - 0.89) / 0.08) * 33))
    if pct >= 0.74:
        return int(round(102 + ((pct - 0.74) / 0.15) * 31))
    if pct >= 0.46:
        return int(round(78 + ((pct - 0.46) / 0.28) * 23))
    return int(round(38 + (pct / 0.46) * 39))


def main():
    pack_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "/Users/dingyumo/.gemini/antigravity/scratch/100bcards/photos_pack")
    manifest_p = pack_dir / "photos.json"
    vision_p = pack_dir / "vision_raw.json"

    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))
    vision_list = json.loads(vision_p.read_text(encoding="utf-8"))
    v_by_id = {v["id"]: v for v in vision_list}

    photos = manifest["photos"]
    n = len(photos)

    # First pass: collect label frequencies across archive for Scarcity axis
    label_freq = Counter()
    mapped_all = {}
    for p in photos:
        v = v_by_id.get(p["id"])
        if not v:
            mapped_all[p["id"]] = []
            continue
        tags = map_labels(v.get("labels", []), v.get("isMono", False))
        mapped_all[p["id"]] = tags
        for t in tags:
            label_freq[t["name"]] += 1

    # Compute raw 6 axes + composite curator score
    aes_vals = [v_by_id.get(p["id"], {}).get("aesthetics", 0.0) for p in photos]
    aes_pcts = percentile_map(aes_vals)

    raw_axes = [[], [], [], [], [], []]  # comp, light, color, mood, moment, scarcity
    composites = []
    util_flags = []

    for i, p in enumerate(photos):
        v = v_by_id.get(p["id"], {})
        ex = p.get("exif", {})
        aes_norm = aes_pcts[i] * 100.0
        is_util = bool(v.get("isUtility", False))
        util_flags.append(is_util)

        period_name, period_bonus = time_period(ex.get("time", ""))
        tags = mapped_all[p["id"]]
        tag_keys = {t["key"] for t in tags}

        comp_raw = v.get("composition", 55.0) * 0.55 + aes_norm * 0.45
        light_raw = v.get("contrast", 55.0) * 0.52 + aes_norm * 0.36 + period_bonus * 1.1 + (5.0 if str(ex.get("ev", "")).startswith("-") else 0.0)
        color_raw = v.get("color", 55.0) * 0.58 + aes_norm * 0.42
        mood_bonus = 10.0 if (tag_keys & MOOD_KEYS or v.get("isMono")) else 0.0
        mood_raw = aes_norm * 0.58 + v.get("contrast", 55.0) * 0.22 + period_bonus * 1.0 + mood_bonus
        moment_bonus = 10.0 if (tag_keys & MOMENT_KEYS) else 0.0
        moment_raw = v.get("sharpness", 55.0) * 0.42 + aes_norm * 0.48 + moment_bonus

        if tags:
            rarest_freq = min(label_freq[t["name"]] for t in tags)
            idf = max(0.0, 1.0 - (rarest_freq / max(1, n))) * 100.0
        else:
            idf = 30.0
        scarcity_raw = aes_norm * 0.62 + idf * 0.38

        if is_util:
            comp_raw -= 28
            light_raw -= 25
            color_raw -= 22
            mood_raw -= 30
            moment_raw -= 28
            scarcity_raw -= 30

        raw_axes[0].append(comp_raw)
        raw_axes[1].append(light_raw)
        raw_axes[2].append(color_raw)
        raw_axes[3].append(mood_raw)
        raw_axes[4].append(moment_raw)
        raw_axes[5].append(scarcity_raw)

        # Master curator score: Apple Aesthetics leads, reinforced by technical & composition signals
        master = (
            aes_norm * 0.60
            + v.get("composition", 55.0) * 0.12
            + v.get("contrast", 55.0) * 0.10
            + v.get("color", 55.0) * 0.08
            + v.get("sharpness", 55.0) * 0.10
            + period_bonus * 0.35
            - (42.0 if is_util else 0.0)
        )
        composites.append(master)

    axis_pcts = [percentile_map(ax) for ax in raw_axes]
    master_pcts = percentile_map(composites)

    tier_counts = [0, 0, 0, 0, 0]
    util_count = sum(util_flags)

    for i, p in enumerate(photos):
        mp = master_pcts[i]
        is_util = util_flags[i]
        if is_util:
            tier = 0
        elif mp >= 0.97:
            tier = 4
        elif mp >= 0.89:
            tier = 3
        elif mp >= 0.74:
            tier = 2
        elif mp >= 0.46:
            tier = 1
        else:
            tier = 0

        tier_counts[tier] += 1
        card_score = pct_to_radar_score(mp)
        radar_scores = [pct_to_radar_score(axis_pcts[a][i]) for a in range(6)]
        radar_ranks = [max(1, int(round((1.0 - axis_pcts[a][i]) * n))) for a in range(6)]

        tags = mapped_all[p["id"]]
        ex = p.get("exif", {})
        period_name, _ = time_period(ex.get("time", ""))

        # Clean poetic scene title (keeps original filename intact in p['filename'])
        if tags:
            ai_title = f"{period_name} · {tags[0]['name']}"
        else:
            ai_title = f"{period_name} · 街拍切片"

        p["tier"] = tier
        p["score"] = card_score
        p["radar"] = radar_scores
        p["radarRanks"] = radar_ranks
        p["aiTitle"] = ai_title
        p["aiUtility"] = is_util
        p["aiAesthetics"] = round(v_by_id.get(p["id"], {}).get("aesthetics", 0.0), 4)
        p["aiTags"] = [
            {"name": t["name"], "desc": t["desc"], "tier": max(0, min(4, tier if idx == 0 else max(0, tier - 1)))}
            for idx, t in enumerate(tags[:3])
        ]

    manifest["aiGraded"] = {
        "engine": "Apple Vision Neural Engine (VNCalculateImageAestheticsScoresRequest + Saliency + Classify)",
        "tierCounts": {"N": tier_counts[0], "R": tier_counts[1], "SR": tier_counts[2], "SSR": tier_counts[3], "UR": tier_counts[4]},
        "utilityDetected": util_count,
        "topScenes": dict(label_freq.most_common(12)),
    }
    manifest_p.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 56)
    print(f"🎯 Apple 神经网络审片分级已写入 photos.json（共 {n} 张）")
    print(f"   UR (传世): {tier_counts[4]:4d} 张 ({tier_counts[4]*100/n:.1f}%)")
    print(f"   SSR(典藏): {tier_counts[3]:4d} 张 ({tier_counts[3]*100/n:.1f}%)")
    print(f"   SR (佳作): {tier_counts[2]:4d} 张 ({tier_counts[2]*100/n:.1f}%)")
    print(f"   R  (精选): {tier_counts[1]:4d} 张 ({tier_counts[1]*100/n:.1f}%)")
    print(f"   N  (日常): {tier_counts[0]:4d} 张 ({tier_counts[0]*100/n:.1f}%)（含 {util_count} 张自动识别的废片/记录图）")
    print(f"🏷️  高频识别画面：{', '.join(f'{k}({v})' for k, v in label_freq.most_common(8))}")
    print("=" * 56)


if __name__ == "__main__":
    main()

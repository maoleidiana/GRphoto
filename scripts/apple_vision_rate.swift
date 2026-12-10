import Foundation
import Vision
import CoreGraphics
import ImageIO

// ============================================================
// Apple Vision Neural Engine Photo Aesthetics Curator (macOS)
// Runs VNCalculateImageAestheticsScoresRequest + Saliency +
// Scene Classification + Tonal/Color Analysis on Apple Silicon
// ============================================================

struct VisionResult: Codable {
    let id: String
    let aesthetics: Double
    let isUtility: Bool
    let composition: Double
    let contrast: Double
    let color: Double
    let sharpness: Double
    let isMono: Bool
    let labels: [String]
}

// Curated Vision identifier -> Chinese photography scene tag
let LABEL_MAP: [(String, String, String)] = [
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

func loadCGImage(path: String) -> CGImage? {
    let url = URL(fileURLWithPath: path)
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    return CGImageSourceCreateImageAtIndex(src, 0, nil)
}

func analyzePixels(_ cg: CGImage) -> (contrast: Double, color: Double, sharpness: Double, isMono: Bool) {
    let size = 64
    var buf = [UInt8](repeating: 0, count: size * size * 4)
    let cs = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: &buf,
        width: size,
        height: size,
        bitsPerComponent: 8,
        bytesPerRow: size * 4,
        space: cs,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else {
        return (55, 55, 55, false)
    }
    ctx.interpolationQuality = .medium
    ctx.draw(cg, in: CGRect(x: 0, y: 0, width: size, height: size))

    let count = size * size
    var lums = [Double](repeating: 0, count: count)
    var sumLum = 0.0
    var sumSat = 0.0
    var warmCount = 0
    var coolCount = 0

    for i in 0..<count {
        let r = Double(buf[i * 4]) / 255.0
        let g = Double(buf[i * 4 + 1]) / 255.0
        let b = Double(buf[i * 4 + 2]) / 255.0
        let lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        lums[i] = lum
        sumLum += lum
        let mx = max(r, max(g, b))
        let mn = min(r, min(g, b))
        let sat = mx > 0.001 ? (mx - mn) / mx : 0.0
        sumSat += sat
        if sat > 0.18 {
            if r > b + 0.08 { warmCount += 1 }
            else if b > r + 0.08 { coolCount += 1 }
        }
    }

    let meanLum = sumLum / Double(count)
    var varLum = 0.0
    for l in lums {
        let d = l - meanLum
        varLum += d * d
    }
    let stdLum = sqrt(varLum / Double(count))

    // Dynamic range p95 - p05
    let sorted = lums.sorted()
    let dr = sorted[Int(Double(count) * 0.95)] - sorted[Int(Double(count) * 0.05)]

    // Gradient / acutance energy
    var gradSum = 0.0
    for y in 1..<(size - 1) {
        for x in 1..<(size - 1) {
            let idx = y * size + x
            let gx = abs(lums[idx + 1] - lums[idx - 1])
            let gy = abs(lums[idx + size] - lums[idx - size])
            gradSum += (gx + gy)
        }
    }
    let avgGrad = gradSum / Double((size - 2) * (size - 2))

    let meanSat = sumSat / Double(count)
    let isMono = meanSat < 0.065

    // Exposure balance penalty if almost pure black or pure white
    let expPenalty = (meanLum < 0.06 || meanLum > 0.94) ? 25.0 : 0.0

    let contrastScore = min(100.0, max(10.0, (stdLum * 210.0 + dr * 55.0) - expPenalty))
    let warmCoolBonus = (warmCount > 120 && coolCount > 120) ? 14.0 : 0.0
    let colorScore: Double
    if isMono {
        // Reward rich silver-gelatin contrast for monochrome photos
        colorScore = min(100.0, max(30.0, contrastScore * 0.92 + 12.0))
    } else {
        // Sweet spot saturation around 0.22 - 0.58 + warm/cool harmony
        let satScore = 100.0 - abs(meanSat - 0.36) * 140.0
        colorScore = min(100.0, max(20.0, satScore * 0.78 + dr * 22.0 + warmCoolBonus - expPenalty))
    }
    let sharpnessScore = min(100.0, max(15.0, avgGrad * 520.0))

    return (contrastScore, colorScore, sharpnessScore, isMono)
}

func compositionFromSaliency(_ obs: VNSaliencyImageObservation?) -> Double {
    guard let objects = obs?.salientObjects, !objects.isEmpty else { return 55.0 }
    // Primary salient object
    let main = objects.max(by: { ($0.boundingBox.width * $0.boundingBox.height) < ($1.boundingBox.width * $1.boundingBox.height) })!
    let box = main.boundingBox
    let cx = Double(box.midX)
    let cy = Double(box.midY)
    let area = Double(box.width * box.height)

    // Distance to nearest rule-of-thirds intersection OR strong center symmetry
    let anchors: [(Double, Double)] = [
        (0.333, 0.333), (0.667, 0.333),
        (0.333, 0.667), (0.667, 0.667),
        (0.5, 0.5),
    ]
    var bestDist = 1.0
    for (ax, ay) in anchors {
        let d = hypot(cx - ax, cy - ay)
        if d < bestDist { bestDist = d }
    }
    let placementScore = max(0.0, 1.0 - bestDist / 0.38) * 65.0
    // Subject size sweet spot: 0.06 to 0.55 of frame
    let areaScore: Double
    if area >= 0.05 && area <= 0.58 {
        areaScore = 35.0
    } else if area < 0.05 {
        areaScore = max(10.0, area / 0.05 * 35.0)
    } else {
        areaScore = max(12.0, (1.0 - (area - 0.58) / 0.45) * 35.0)
    }
    return min(100.0, max(20.0, placementScore + areaScore))
}

func rateOne(id: String, imgPath: String) -> VisionResult? {
    guard let cg = loadCGImage(path: imgPath) else { return nil }
    let pix = analyzePixels(cg)

    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    let aesReq = VNCalculateImageAestheticsScoresRequest()
    let salReq = VNGenerateAttentionBasedSaliencyImageRequest()
    let clsReq = VNClassifyImageRequest()

    do {
        try handler.perform([aesReq, salReq, clsReq])
    } catch {
        return nil
    }

    let aesObs = aesReq.results?.first
    let aesScore = Double(aesObs?.overallScore ?? 0.0)
    let isUtil = aesObs?.isUtility ?? false
    let compScore = compositionFromSaliency(salReq.results?.first)

    var labels: [String] = []
    if let clsResults = clsReq.results {
        for obs in clsResults.prefix(12) {
            if obs.confidence >= 0.22 {
                labels.append(obs.identifier.lowercased())
            }
        }
    }

    return VisionResult(
        id: id,
        aesthetics: aesScore,
        isUtility: isUtil,
        composition: compScore,
        contrast: pix.contrast,
        color: pix.color,
        sharpness: pix.sharpness,
        isMono: pix.isMono,
        labels: labels
    )
}

// ---- Main Entry ----
guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: apple_vision_rate <photos_pack_dir>\n", stderr)
    exit(1)
}

let packDir = URL(fileURLWithPath: CommandLine.arguments[1])
let manifestURL = packDir.appendingPathComponent("photos.json")
let outURL = packDir.appendingPathComponent("vision_raw.json")

guard let data = try? Data(contentsOf: manifestURL),
      let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
      let photos = json["photos"] as? [[String: Any]] else {
    fputs("Failed to read photos.json\n", stderr)
    exit(1)
}

let total = photos.count
print("🧠 启动 Apple M5 Pro 神经网络引擎审片：共 \(total) 张照片...")
let t0 = Date()

var items: [(String, String)] = []
for p in photos {
    if let id = p["id"] as? String, let thumb = p["thumb"] as? String {
        items.append((id, packDir.appendingPathComponent(thumb).path))
    }
}

let lock = NSLock()
var results = [VisionResult]()
results.reserveCapacity(total)
var done = 0
let sem = DispatchSemaphore(value: 8)
let queue = DispatchQueue(label: "vision.pool", attributes: .concurrent)
let group = DispatchGroup()

for (id, path) in items {
    sem.wait()
    group.enter()
    queue.async {
        defer {
            sem.signal()
            group.leave()
        }
        autoreleasepool {
            let res = rateOne(id: id, imgPath: path)
            lock.lock()
            if let r = res { results.append(r) }
            done += 1
            if done % 50 == 0 || done == total {
                let elapsed = max(0.01, Date().timeIntervalSince(t0))
                let rate = Double(done) / elapsed
                let eta = Int(Double(total - done) / max(0.1, rate))
                fputs(String(format: "\r审片进度: [%4d/%d] %5.1f%% | %5.1f 张/秒 | 剩余 ~%ds   ", done, total, Double(done) * 100.0 / Double(total), rate, eta), stdout)
                fflush(stdout)
            }
            lock.unlock()
        }
    }
}

group.wait()
let elapsed = Date().timeIntervalSince(t0)
print(String(format: "\n✅ Apple Vision 审片完成！共评估 %d 张，耗时 %.1f 秒（%.1f 张/秒）", results.count, elapsed, Double(results.count) / max(0.01, elapsed)))

let enc = JSONEncoder()
let outData = try enc.encode(results)
try outData.write(to: outURL)
print("📄 已写入原始特征：\(outURL.path)")

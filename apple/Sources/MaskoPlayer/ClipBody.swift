import CoreGraphics
import Foundation
import Metal

/// Where a clip's visible body sits in its picture.
public enum MaskoClipBody {
    /// The box around the visible pixels of a stacked AV1 clip (colour above,
    /// transparency below), joined over `samples` frames spread across the
    /// clip, as fractions of the picture with 0,0 at the top left. Nil when
    /// the file is not a stacked AV1 clip, cannot be decoded or shows
    /// nothing. Decodes with dav1d on the calling task, so call it off the
    /// main thread; a 4 second clip at 720 pixels takes a fraction of a second.
    public static func measure(_ file: URL, samples: Int = 5) async -> CGRect? {
        guard let clip = try? await AV1Clip.read(file), !clip.frames.isEmpty,
            let device = MTLCreateSystemDefaultDevice(),
            let decoder = SoftwareAV1(device: device)
        else { return nil }
        let wanted = sampleFrames(count: clip.frames.count, samples: samples)
        guard let last = wanted.max() else { return nil }
        var box: (minX: Int, minY: Int, maxX: Int, maxY: Int)?
        var shown = 0
        for index in 0...last {
            guard let decoded = try? decoder.decode(clip.frames[index], format: clip.format) else { continue }
            defer { shown += 1 }
            guard wanted.contains(shown), let found = visibleBox(of: decoded) else { continue }
            box = box.map {
                (min($0.minX, found.minX), min($0.minY, found.minY), max($0.maxX, found.maxX), max($0.maxY, found.maxY))
            } ?? found
        }
        let width = clip.width
        let height = clip.height / 2
        guard let box, width > 0, height > 0 else { return nil }
        return CGRect(
            x: CGFloat(box.minX) / CGFloat(width),
            y: CGFloat(box.minY) / CGFloat(height),
            width: CGFloat(box.maxX - box.minX) / CGFloat(width),
            height: CGFloat(box.maxY - box.minY) / CGFloat(height)
        )
    }

    /// `samples` frame numbers from 5% to 95% of a clip of `count` frames. Pure.
    static func sampleFrames(count: Int, samples: Int) -> Set<Int> {
        guard count > 0, samples > 0 else { return [] }
        guard samples > 1, count > 1 else { return [count / 2] }
        let first = Double(count - 1) * 0.05
        let last = Double(count - 1) * 0.95
        let step = (last - first) / Double(samples - 1)
        return Set((0..<samples).map { Int((first + step * Double($0)).rounded()) })
    }

    /// The visible pixels' box in a decoded stacked frame, in pixels of its
    /// colour half, the right and bottom edges exclusive: transparency is
    /// the luma of the bottom half, in video range.
    private static func visibleBox(of frame: DecodedFrame) -> (minX: Int, minY: Int, maxX: Int, maxY: Int)? {
        guard let luma = frame.planes.first else { return nil }
        let width = luma.width
        let height = luma.height / 2
        guard width > 0, height > 0 else { return nil }
        var bytes = [UInt8](repeating: 0, count: width * height)
        luma.getBytes(&bytes, bytesPerRow: width, from: MTLRegionMake2D(0, height, width, height), mipmapLevel: 0)
        return visibleBox(mask: bytes, width: width, height: height)
    }

    /// The box of the mask values above about 4% opacity, edges exclusive. Pure.
    static func visibleBox(mask: [UInt8], width: Int, height: Int) -> (minX: Int, minY: Int, maxX: Int, maxY: Int)? {
        // Video range: 16 is fully transparent; 26 is about 4% opaque.
        let threshold: UInt8 = 26
        var minX = width, minY = height, maxX = -1, maxY = -1
        for y in 0..<height {
            let row = y * width
            for x in 0..<width where mask[row + x] > threshold {
                if x < minX { minX = x }
                if x > maxX { maxX = x }
                if y < minY { minY = y }
                maxY = y
            }
        }
        guard maxX >= minX, maxY >= minY else { return nil }
        return (minX, minY, maxX + 1, maxY + 1)
    }
}

import XCTest

@testable import MaskoPlayer

final class ClipBodyTests: XCTestCase {
    let clips = Bundle.module.url(forResource: "Clips", withExtension: nil)!

    func testAStackedAV1ClipsBodyIsInsideItsPicture() async throws {
        let measured = await MaskoClipBody.measure(clips.appendingPathComponent("loop-av1.mp4"))
        let box = try XCTUnwrap(measured)
        XCTAssertGreaterThan(box.minX, 0, "the corners are transparent")
        XCTAssertGreaterThan(box.minY, 0)
        XCTAssertLessThan(box.maxX, 1)
        XCTAssertLessThan(box.maxY, 1)
        XCTAssertTrue(box.contains(CGPoint(x: 0.5, y: 0.5)), "the centre is opaque")
    }

    func testAnHEVCClipIsNotMeasured() async {
        let box = await MaskoClipBody.measure(clips.appendingPathComponent("loop.mov"))
        XCTAssertNil(box)
    }

    func testSamplesSpreadFromFiveToNinetyFivePercent() {
        XCTAssertEqual(MaskoClipBody.sampleFrames(count: 101, samples: 5), [5, 28, 50, 73, 95])
        XCTAssertEqual(MaskoClipBody.sampleFrames(count: 1, samples: 5), [0])
        XCTAssertEqual(MaskoClipBody.sampleFrames(count: 0, samples: 5), [])
    }

    func testTheBoxKeepsOnlyPixelsAboveTheThreshold() {
        // 4 by 3, video range: 16 transparent, 26 still too faint, 200 opaque.
        let mask: [UInt8] = [
            16, 26, 16, 16,
            16, 200, 200, 16,
            16, 16, 200, 16,
        ]
        let box = MaskoClipBody.visibleBox(mask: mask, width: 4, height: 3)
        XCTAssertEqual(box?.minX, 1)
        XCTAssertEqual(box?.minY, 1)
        XCTAssertEqual(box?.maxX, 3)
        XCTAssertEqual(box?.maxY, 3)
        XCTAssertNil(MaskoClipBody.visibleBox(mask: [16, 16], width: 2, height: 1))
    }
}

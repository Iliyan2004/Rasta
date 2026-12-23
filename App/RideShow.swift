import ActivityKit
import AVKit
import SwiftUI

/// Shows a drive outside the app: the card on the lock screen, and a small window that floats over other apps.
@MainActor
final class RideShow: NSObject {
    /// Lies behind the web view, where the turn card is: the window grows out of it when you leave the app.
    let screen = Screen()
    private var card: Activity<RideAttributes>?
    private var shown: Ride?                    // on the card
    private var drawn: Ride?                    // in the window
    private var at = Date.distantPast, drawnAt = Date.distantPast
    private var window: AVPictureInPictureController?
    static let size = CGSize(width: 340, height: 158)
    private static let scale = 3.0

    final class Screen: UIView {
        override class var layerClass: AnyClass { AVSampleBufferDisplayLayer.self }
        var video: AVSampleBufferDisplayLayer { layer as! AVSampleBufferDisplayLayer }
    }

    override init() {
        super.init()
        clear()                                 // a card left behind by a drive that was cut off
        // when the app is closed for good the card must go with it
        NotificationCenter.default.addObserver(forName: UIApplication.willTerminateNotification, object: nil, queue: .main) { _ in
            let gone = DispatchSemaphore(value: 0)
            Task.detached {
                for card in Activity<RideAttributes>.activities { await card.end(nil, dismissalPolicy: .immediate) }
                gone.signal()
            }
            _ = gone.wait(timeout: .now() + 1.5)
        }
    }

    private func clear() {
        let keep = card?.id
        Task { for old in Activity<RideAttributes>.activities where old.id != keep { await old.end(nil, dismissalPolicy: .immediate) } }
    }

    /// A drive starts, or goes on with a new route. iOS allows a new card only while the app is on the screen.
    func start(_ ride: Ride, floating: Bool) {
        if card?.activityState != .active {
            do {
                card = try Activity.request(attributes: RideAttributes(), content: .init(state: ride, staleDate: nil))
                shown = ride
                at = Date()
                clear()
            } catch { NSLog("Rasta: no card on the lock screen: \(error)") }
        }
        if floating { open() } else { close() }
        update(ride, front: true, now: true)
    }

    func stop() {
        card = nil
        shown = nil
        clear()
        close()
    }

    func update(_ ride: Ride, front: Bool, now: Bool = false) {
        // nobody sees either of them while the app is on the screen, so they are refreshed less often there
        if window != nil, ride != drawn, now || !front || Date().timeIntervalSince(drawnAt) > 5 { draw(ride) }
        let turn = ride.kind != shown?.kind || ride.road != shown?.road || ride.lost != shown?.lost || ride.arrived != shown?.arrived
        guard let card, ride != shown, now || turn || Date().timeIntervalSince(at) > (front ? 15 : 0.9) else { return }
        shown = ride
        at = Date()
        Task { await card.update(.init(state: ride, staleDate: nil)) }
    }

    // ---------------------------------------------------------------- the small window
    private func open() {
        guard window == nil, AVPictureInPictureController.isPictureInPictureSupported() else { return }
        let made = AVPictureInPictureController(contentSource: .init(sampleBufferDisplayLayer: screen.video, playbackDelegate: self))
        made.canStartPictureInPictureAutomaticallyFromInline = true
        made.requiresLinearPlayback = true          // no buttons to skip ahead
        made.delegate = self
        window = made
        drawn = nil
    }

    private func close() {
        guard window != nil else { return }
        window?.stopPictureInPicture()
        window = nil
        drawn = nil
        screen.video.sampleBufferRenderer.flush(removingDisplayedImage: true, completionHandler: nil)
    }

    /// Back in the app: the window is no longer needed.
    func fold() { if window?.isPictureInPictureActive == true { window?.stopPictureInPicture() } }

    private func draw(_ ride: Ride) {
        let wide = Int(Self.size.width * Self.scale), high = Int(Self.size.height * Self.scale)
        let options: [CFString: Any] = [kCVPixelBufferIOSurfacePropertiesKey: [String: Any](), kCVPixelBufferCGBitmapContextCompatibilityKey: true]
        var made: CVPixelBuffer?
        guard CVPixelBufferCreate(nil, wide, high, kCVPixelFormatType_32BGRA, options as CFDictionary, &made) == kCVReturnSuccess, let picture = made else { return }
        CVPixelBufferLockBaseAddress(picture, [])
        if let paper = CGContext(data: CVPixelBufferGetBaseAddress(picture), width: wide, height: high, bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(picture),
                                 space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue) {
            paper.scaleBy(x: Self.scale, y: Self.scale)
            ImageRenderer(content: RideView(ride: ride).frame(width: Self.size.width, height: Self.size.height).background(RideView.ink)).render { _, draw in draw(paper) }
        }
        CVPixelBufferUnlockBaseAddress(picture, [])

        var format: CMVideoFormatDescription?, sample: CMSampleBuffer?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: nil, imageBuffer: picture, formatDescriptionOut: &format)
        guard let format else { return }
        var time = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: CMClockGetTime(CMClockGetHostTimeClock()), decodeTimeStamp: .invalid)
        CMSampleBufferCreateReadyWithImageBuffer(allocator: nil, imageBuffer: picture, formatDescription: format, sampleTiming: &time, sampleBufferOut: &sample)
        guard let sample else { return }
        if let notes = CMSampleBufferGetSampleAttachmentsArray(sample, createIfNecessary: true) as? [NSMutableDictionary] {
            notes.first?[kCMSampleAttachmentKey_DisplayImmediately as String] = true
        }
        let video = screen.video.sampleBufferRenderer
        if video.status == .failed || video.requiresFlushToResumeDecoding { video.flush() }
        video.enqueue(sample)
        drawn = ride
        drawnAt = Date()
    }
}

extension RideShow: AVPictureInPictureControllerDelegate, AVPictureInPictureSampleBufferPlaybackDelegate {
    nonisolated func pictureInPictureControllerDidStartPictureInPicture(_ controller: AVPictureInPictureController) { NSLog("Rasta: small window open") }
    nonisolated func pictureInPictureControllerDidStopPictureInPicture(_ controller: AVPictureInPictureController) { NSLog("Rasta: small window closed") }
    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, failedToStartPictureInPictureWithError error: Error) { NSLog("Rasta: no small window: \(error)") }
    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, restoreUserInterfaceForPictureInPictureStopWithCompletionHandler done: @escaping (Bool) -> Void) { done(true) }

    // it is no film: always running, without a beginning or an end
    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, setPlaying playing: Bool) {}
    nonisolated func pictureInPictureControllerTimeRangeForPlayback(_ controller: AVPictureInPictureController) -> CMTimeRange { CMTimeRange(start: .negativeInfinity, duration: .positiveInfinity) }
    nonisolated func pictureInPictureControllerIsPlaybackPaused(_ controller: AVPictureInPictureController) -> Bool { false }
    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, didTransitionToRenderSize size: CMVideoDimensions) {}
    nonisolated func pictureInPictureController(_ controller: AVPictureInPictureController, skipByInterval interval: CMTime, completion done: @escaping () -> Void) { done() }
}

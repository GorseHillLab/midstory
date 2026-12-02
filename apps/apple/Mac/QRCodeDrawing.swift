import Foundation
import CoreImage
import CoreImage.CIFilterBuiltins
import AppKit
import MidstoryKit

/// Core Image's QR generator (the kernel stays standard-library-only and draws no QR).
struct CoreImageQR: QRDrawing {
    struct Failure: LocalizedError { var errorDescription: String? { "The QR code could not be drawn." } }

    func pngData(for payload: String) throws -> Data {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(payload.utf8)
        filter.correctionLevel = "M"
        guard let image = filter.outputImage else { throw Failure() }
        // Scale by whole steps so the modules stay sharp.
        let scaled = image.transformed(by: CGAffineTransform(scaleX: 8, y: 8))
        let rep = NSBitmapImageRep(ciImage: scaled)
        guard let png = rep.representation(using: .png, properties: [:]) else { throw Failure() }
        return png
    }
}

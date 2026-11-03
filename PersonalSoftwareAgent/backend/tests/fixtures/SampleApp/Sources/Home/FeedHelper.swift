import Foundation

struct FeedHelper {
    func fetchBanner() {
        Router<FeedEndPoints>().request(FeedEndPoints.banner) { _ in }
    }
}

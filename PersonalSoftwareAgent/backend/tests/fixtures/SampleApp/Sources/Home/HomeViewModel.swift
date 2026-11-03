import Foundation

final class HomeViewModel {
    func load() {
        let router = Router<FeedEndPoints>()
        router.request(.getFeed) { _ in }
        FeedHelper().fetchBanner()
    }
}

import Foundation

enum FeedEndPoints {
    case getFeed
    case banner

    var path: String {
        switch self {
        case .getFeed:
            return "/api/feed"
        case .banner:
            //return "/api/old-banner"
            return "/api/banner"
        }
    }
}

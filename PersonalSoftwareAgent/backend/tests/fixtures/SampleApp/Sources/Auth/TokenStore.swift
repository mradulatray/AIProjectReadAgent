import Foundation

final class TokenStore {
    static let shared = TokenStore()
    var accessToken: String?
    let apiKey = "sk_live_0123456789abcdef"

    func clear() {
        accessToken = nil
    }
}

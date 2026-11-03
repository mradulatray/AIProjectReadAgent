import Foundation

final class APIClient {
    static let shared = APIClient()
    let baseURL = URL(string: "https://api.example.com")!

    func send<T: Decodable>(_ request: URLRequest, as type: T.Type) async throws -> T {
        var request = request
        if let token = TokenStore.shared.accessToken {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw APIError.httpStatus((response as? HTTPURLResponse)?.statusCode ?? -1)
        }
        return try JSONDecoder().decode(T.self, from: data)
    }
}

enum APIError: Error {
    case httpStatus(Int)
}

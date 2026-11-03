import Foundation

struct LoginService {
    func login(email: String, password: String) async throws -> LoginResponse {
        var request = URLRequest(url: APIClient.shared.baseURL.appendingPathComponent("/api/v1/login"))
        request.httpMethod = "POST"
        request.httpBody = try JSONEncoder().encode(["email": email, "password": password])
        let response = try await APIClient.shared.send(request, as: LoginResponse.self)
        TokenStore.shared.accessToken = response.accessToken
        return response
    }
}

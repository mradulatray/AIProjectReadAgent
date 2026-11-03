import UIKit

final class LoginViewController: UIViewController {
    private let loginService = LoginService()

    @objc func didTapLogin() {
        Task {
            do {
                _ = try await loginService.login(email: "a@b.c", password: "pw")
                navigationController?.pushViewController(HomeViewController(), animated: true)
            } catch {
                showAlert(message: "Login failed: \(error)")
            }
        }
    }
}

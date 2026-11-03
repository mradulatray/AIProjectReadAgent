import UIKit

final class HomeViewController: UIViewController {
    var viewModel = HomeViewModel()

    override func viewDidLoad() {
        super.viewDidLoad()
        viewModel.load()
    }
}

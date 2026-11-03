import Foundation

final class UnrelatedScreen {
    func open() {
        let router = Router<ReminderEndPoints>()
        router.request(.remindUser) { _ in }
    }
}

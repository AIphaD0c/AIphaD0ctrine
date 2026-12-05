import Foundation
import Virtualization

@main
struct VMStage {
    @MainActor static func main() async throws {
        let arguments = CommandLine.arguments
        guard arguments.count == 4 else {
            throw NSError(domain: "F7MediaArguments", code: 1)
        }
        let config = VZVirtualMachineConfiguration()
        let boot = VZLinuxBootLoader(kernelURL: URL(fileURLWithPath: arguments[1]))
        boot.initialRamdiskURL = URL(fileURLWithPath: arguments[2])
        boot.commandLine = "console=hvc0 rdinit=/init quiet"
        config.bootLoader = boot
        config.cpuCount = 2
        config.memorySize = 8 * 1024 * 1024 * 1024
        config.networkDevices = []
        config.directorySharingDevices = []
        config.socketDevices = []
        config.storageDevices = []
        config.graphicsDevices = []

        let console = VZVirtioConsoleDeviceSerialPortConfiguration()
        console.attachment = try VZFileSerialPortAttachment(
            url: URL(fileURLWithPath: arguments[3]), append: false
        )
        config.serialPorts = [console]
        try config.validate()
        let vm = VZVirtualMachine(configuration: config)
        try await vm.start()
        let start = ContinuousClock.now
        var sawEnd = false
        while start.duration(to: .now) < .seconds(75) && vm.state == .running {
            let log = try? String(contentsOfFile: arguments[3], encoding: .utf8)
            if log?.contains("F7_ISOLATED_STAGE_COMPLETE") == true {
                sawEnd = true
                break
            }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        if vm.canStop {
            try await vm.stop()
        }
        guard vm.state == .stopped && sawEnd else {
            throw NSError(domain: "F7MediaGuestIncomplete", code: 1)
        }
    }
}

// Disposable macOS integration fixture. No default keychain or arbitrary message signing.
// The file-based APIs are confined to this test so it can select a private database.
import Foundation
import Security
import CryptoKit

#if MANDATE
let role = "mandate"
#elseif PRODUCER
let role = "producer"
#elseif REVIEWER
let role = "reviewer"
#elseif CONTROLLER
let role = "controller"
#else
#error("Missing fixture role")
#endif

func check(_ status: OSStatus) {
    if status != errSecSuccess {
        print(status)
        exit(1)
    }
}

func hex(_ data: Data) -> String {
    data.map { String(format: "%02x", $0) }.joined()
}

func input() -> String {
    guard let value = readLine(), value.utf8.count == 64,
          value.allSatisfy({ $0.isHexDigit && !$0.isUppercase }) else { exit(2) }
    return value
}

guard CommandLine.arguments.count == 3 else { exit(2) }
let op = CommandLine.arguments[1]
let target = CommandLine.arguments[2]
let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
guard root.lastPathComponent.hasPrefix("pt-solo-test-") else { exit(2) }
let path = root.appendingPathComponent("fixture.keychain").path
check(SecKeychainSetUserInteractionAllowed(false))
var ref: SecKeychain?
if op == "new" && role == "controller" {
    let unlockBytes = Data(input().utf8)
    check(unlockBytes.withUnsafeBytes {
        SecKeychainCreate(path, UInt32($0.count), $0.baseAddress!, false, nil, &ref)
    })
} else {
    var info = stat()
    guard lstat(path, &info) == 0, info.st_uid == getuid(), info.st_nlink == 1,
          info.st_mode & S_IFMT == S_IFREG, info.st_mode & 0o077 == 0 else { exit(2) }
    check(SecKeychainOpen(path, &ref))
}
guard let chain = ref else { exit(2) }

#if CONTROLLER
switch op {
case "new": break
case "unlock":
    let unlockBytes = Data(input().utf8)
    check(unlockBytes.withUnsafeBytes {
        SecKeychainUnlock(chain, UInt32($0.count), $0.baseAddress!, true)
    })
case "lock": check(SecKeychainLock(chain))
default: exit(2)
}
#else
let service = "org.peaktrade.offline-fixture.v1"
let serviceSize = UInt32(service.utf8.count)
guard ["mandate", "producer", "reviewer"].contains(target) else { exit(2) }
let size = UInt32(target.utf8.count)
switch op {
case "add":
    guard target == role else { exit(2) }
    let key = Curve25519.Signing.PrivateKey()
    check(key.rawRepresentation.withUnsafeBytes {
        SecKeychainAddGenericPassword(chain, serviceSize, service, size, role,
                                      UInt32($0.count), $0.baseAddress!, nil)
    })
    print(hex(key.publicKey.rawRepresentation))
case "prove", "decision":
    let profile = input()
    let challenge = input()
    var length: UInt32 = 0
    var buffer: UnsafeMutableRawPointer?
    check(SecKeychainFindGenericPassword(chain, serviceSize, service, size, target,
                                         &length, &buffer, nil))
    guard let bytes = buffer else { exit(2) }
    defer { SecKeychainItemFreeContent(nil, bytes) }
    // A cross-role read must fail at the OS boundary, before this guard.
    guard target == role, length == 32 else { exit(3) }
    let key = try Curve25519.Signing.PrivateKey(
        rawRepresentation: Data(bytes: bytes, count: Int(length)))
    let body: [String: Any]
    if op == "prove" {
        body = ["authority": "NONE", "schema": "solo.possession.v1",
                "challenge": challenge, "profile": profile, "role": role]
    } else {
        guard let stage = readLine(), let text = readLine(), let at = Int(text), at > 0,
              (stage == "REQUEST" && role != "producer")
              || (stage == "CAPTURE" && role != "mandate") else { exit(2) }
        body = ["authority": "NONE", "schema": "solo.decision.v1",
                "subject": challenge, "profile": profile, "role": role, "stage": stage, "at": at]
    }
    let message = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
    print(hex(try key.signature(for: message)))
default: exit(2)
}
#endif

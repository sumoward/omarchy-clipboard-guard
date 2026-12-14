import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "sumoward.clipboard-guard"

  readonly property string program: decodeURIComponent(Qt.resolvedUrl("omarchy-clipboard-guard").toString().replace(/^file:\/\//, ""))
  readonly property string statePath: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/omarchy/clipboard-guard/state.json"
  readonly property string configPath: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config") + "/omarchy/clipboard-guard/config.json"

  property var guardState: null
  property bool refreshPending: false
  property bool error: false
  property bool popupOpen: false
  // The CLI exits with this status when a wipe left the active clipboard or the
  // running Omarchy clipboard history untouched.
  readonly property int exitPartial: 3
  property string partialWipeText: ""

  readonly property bool ephemeralOn: guardState !== null && guardState.ephemeral === true
  readonly property bool autoScrubOn: guardState !== null && guardState.auto_scrub === true
  readonly property int ttlSeconds: guardState !== null ? guardState.ttl_seconds : 30
  readonly property int scrubbedCount: guardState !== null ? guardState.scrubbed_count : 0
  readonly property int purgedCount: guardState !== null ? guardState.purged_count : 0
  readonly property int totalProtected: scrubbedCount + purgedCount
  readonly property int historyCount: guardState !== null ? guardState.history_count : 0
  readonly property int pendingSecrets: guardState !== null ? guardState.pending_secrets : 0
  readonly property string protectionState: guardState !== null ? guardState.protection_state : "idle"
  readonly property bool partialWipe: root.partialWipeText !== "" || (guardState !== null && guardState.last_partial_wipe === true)
  readonly property string partialWipeDetail: root.partialWipeText !== ""
    ? root.partialWipeText
    : (guardState !== null && guardState.last_error ? guardState.last_error : "")

  readonly property var ttlOptions: [
    { label: "0s", seconds: 0 },
    { label: "15s", seconds: 15 },
    { label: "30s", seconds: 30 },
    { label: "60s", seconds: 60 },
    { label: "5m", seconds: 300 }
  ]

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function refresh() {
    if (statusProcess.running) {
      refreshPending = true
    } else {
      statusProcess.running = true
    }
  }

  function wipeErrors(text) {
    try {
      var result = JSON.parse(String(text || "").trim())
      if (result && Array.isArray(result.errors) && result.errors.length > 0) return result.errors.join("; ")
    } catch (e) {}
    return "active clipboard or running clipboard history was not cleared"
  }

  function handleWipeExit(exitCode, output) {
    if (exitCode === root.exitPartial) {
      root.partialWipeText = root.wipeErrors(output)
    } else if (exitCode === 0) {
      root.partialWipeText = ""
    } else {
      root.error = true
    }
    root.refresh()
  }

  function runAction(args) {
    if (actionProcess.running) return
    actionProcess.command = [root.program].concat(args)
    actionProcess.running = true
  }

  Component.onCompleted: refresh()

  FileView {
    path: root.guardState === null ? "" : root.statePath
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.refresh()
  }

  FileView {
    path: root.guardState === null ? "" : root.configPath
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.refresh()
  }

  Timer {
    interval: root.guardState !== null ? Math.max(2000, root.guardState.poll_interval_seconds * 1000) : 5000
    repeat: true
    running: root.autoScrubOn
    onTriggered: {
      if (!scrubProcess.running) {
        scrubProcess.running = true
      }
    }
  }

  Process {
    id: statusProcess
    command: [root.program, "status", "--json"]
    stdout: StdioCollector {
      onStreamFinished: {
        if (!text.trim()) return
        try {
          root.guardState = JSON.parse(text)
          root.error = false
        } catch (e) {
          root.error = true
        }
      }
    }
    onExited: function(exitCode) {
      if (exitCode !== 0) root.error = true
      if (root.refreshPending) {
        root.refreshPending = false
        Qt.callLater(root.refresh)
      }
    }
  }

  Process {
    id: scrubProcess
    command: [root.program, "scrub", "--json"]
    stdout: StdioCollector { id: scrubOutput }
    onExited: function(exitCode) {
      if (exitCode === root.exitPartial) root.partialWipeText = root.wipeErrors(scrubOutput.text)
      root.refresh()
    }
  }

  Process {
    id: actionProcess
    stdout: StdioCollector { id: actionOutput }
    onExited: function(exitCode) {
      root.handleWipeExit(exitCode, actionOutput.text)
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: {
      if (root.error) return "󰒃 !"
      var icon = root.ephemeralOn ? "󰌾" : (root.autoScrubOn ? "󰒃" : "󰒄")
      if (root.partialWipe) return icon + " !"
      if (root.pendingSecrets > 0) return icon + " " + root.totalProtected + " · " + root.pendingSecrets
      return root.totalProtected > 0 ? (icon + " " + root.totalProtected) : icon
    }
    dimmed: !root.ephemeralOn && !root.autoScrubOn && !root.partialWipe
    fixedHeight: vertical ? labelWidth + 16 : -1
    textRotation: vertical ? 90 : 0
    tooltipText: root.error
      ? "Clipboard Guard could not run. Try omarchy-clipboard-guard status in a terminal."
      : (root.partialWipe
          ? "Partial wipe: " + root.partialWipeDetail + "\nRight click to retry the wipe."
          : (root.guardState ? root.guardState.tooltip + "\nLeft click: panel · Right click: wipe now · Middle click: scrub now" : "Clipboard Guard is loading"))
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.runAction(["purge"])
      } else if (mouseButton === Qt.MiddleButton) {
        root.runAction(["scrub", "--immediate"])
      } else {
        root.popupOpen = !root.popupOpen
        if (root.popupOpen) root.refresh()
      }
    }
  }

  PopupWindow {
    id: popup
    visible: root.popupOpen
    anchor.item: button
    anchor.edges: Edges.Bottom
    anchor.gravity: Edges.Bottom
    implicitWidth: 320
    implicitHeight: panelContent.implicitHeight + 28
    color: "transparent"

    Rectangle {
      anchors.fill: parent
      radius: Commons.Style.cornerRadius > 0 ? Commons.Style.cornerRadius : 12
      color: Commons.Color.popups.background || "#181a24"
      border.width: 1
      border.color: Commons.Style.normalBorderColor || "#2d3245"

      ColumnLayout {
        id: panelContent
        anchors.fill: parent
        anchors.margins: 14
        spacing: 12

        RowLayout {
          Layout.fillWidth: true
          spacing: 8

          Text {
            text: root.ephemeralOn ? "󰌾" : (root.autoScrubOn ? "󰒃" : "󰒄")
            font.pixelSize: 16
            color: root.ephemeralOn
              ? (Commons.Color.accent || "#7aa2f7")
              : (root.autoScrubOn ? (Commons.Color.accent || "#9ece6a") : (Commons.Color.muted || "#7a829e"))
          }

          Text {
            text: "Clipboard Guard"
            font.pixelSize: 14
            font.bold: true
            color: Commons.Color.foreground || "#e4e8f5"
            Layout.fillWidth: true
          }

          Rectangle {
            radius: 10
            implicitWidth: statusBadge.implicitWidth + 14
            implicitHeight: 22
            color: root.ephemeralOn
              ? (Commons.Style.selectedAccentFill || "#25314d")
              : (root.autoScrubOn ? (Commons.Style.selectedAccentFill || "#203326") : (Commons.Style.normalFill || "#232635"))

            Text {
              id: statusBadge
              anchors.centerIn: parent
              text: root.ephemeralOn ? "Ephemeral" : (root.autoScrubOn ? "Protected" : "Idle")
              font.pixelSize: 11
              font.bold: true
              color: root.ephemeralOn
                ? (Commons.Color.accent || "#7aa2f7")
                : (root.autoScrubOn ? (Commons.Color.accent || "#9ece6a") : (Commons.Color.muted || "#9aa2be"))
            }
          }
        }

        RowLayout {
          Layout.fillWidth: true
          spacing: 8

          Repeater {
            model: [
              { label: "Scrubbed", value: String(root.scrubbedCount) },
              { label: "Purged", value: String(root.purgedCount) },
              { label: "History", value: String(root.historyCount) }
            ]

            Rectangle {
              Layout.fillWidth: true
              implicitHeight: 46
              radius: 8
              color: Commons.Style.normalFill || "#202331"
              border.width: 1
              border.color: Commons.Style.normalBorderColor || "#292e40"

              ColumnLayout {
                anchors.centerIn: parent
                spacing: 2

                Text {
                  Layout.alignment: Qt.AlignHCenter
                  text: modelData.value
                  font.pixelSize: 15
                  font.bold: true
                  color: Commons.Color.foreground || "#e4e8f5"
                }

                Text {
                  Layout.alignment: Qt.AlignHCenter
                  text: modelData.label
                  font.pixelSize: 10
                  color: Commons.Color.muted || "#8a93b0"
                }
              }
            }
          }
        }

        Rectangle {
          id: partialWipeBanner
          Layout.fillWidth: true
          visible: root.partialWipe
          implicitHeight: partialWipeLabel.implicitHeight + 12
          radius: 6
          color: Qt.rgba(Commons.Color.urgent.r, Commons.Color.urgent.g, Commons.Color.urgent.b, 0.18) || "#3a1d24"
          border.width: 1
          border.color: Commons.Color.urgent || "#f7768e"

          Text {
            id: partialWipeLabel
            anchors.fill: parent
            anchors.margins: 6
            wrapMode: Text.Wrap
            text: "Partial wipe: " + root.partialWipeDetail
            font.pixelSize: 11
            color: Commons.Color.urgent || "#f7768e"
          }
        }

        Rectangle {
          Layout.fillWidth: true
          visible: root.pendingSecrets > 0
          implicitHeight: 28
          radius: 6
          color: Qt.rgba(Commons.Color.warning.r, Commons.Color.warning.g, Commons.Color.warning.b, 0.18) || "#3a2e1d"
          border.width: 1
          border.color: Commons.Color.warning || "#e0af68"

          Text {
            anchors.centerIn: parent
            text: root.pendingSecrets + " secret(s) expiring in " + (root.guardState && root.guardState.next_scrub_in !== null ? root.guardState.next_scrub_in : root.ttlSeconds) + "s"
            font.pixelSize: 11
            color: Commons.Color.warning || "#e0af68"
          }
        }

        RowLayout {
          Layout.fillWidth: true
          spacing: 10

          ColumnLayout {
            Layout.fillWidth: true
            spacing: 2

            Text {
              text: "Ephemeral Mode"
              font.pixelSize: 12
              font.bold: true
              color: Commons.Color.foreground || "#e4e8f5"
            }

            Text {
              text: "Wipe history on lock, logout, and boot"
              font.pixelSize: 10
              color: Commons.Color.muted || "#8a93b0"
            }
          }

          Rectangle {
            id: ephemeralSwitch
            implicitWidth: 42
            implicitHeight: 22
            radius: 11
            color: root.ephemeralOn
              ? (Commons.Color.accent || "#7aa2f7")
              : (Commons.Style.normalFill || "#2b3042")

            Rectangle {
              width: 16
              height: 16
              radius: 8
              anchors.verticalCenter: parent.verticalCenter
              x: root.ephemeralOn ? parent.width - width - 3 : 3
              color: Commons.Color.background || "#ffffff"
              Behavior on x { NumberAnimation { duration: 120 } }
            }

            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: root.runAction(["ephemeral", "toggle"])
            }
          }
        }

        RowLayout {
          Layout.fillWidth: true
          spacing: 10

          ColumnLayout {
            Layout.fillWidth: true
            spacing: 2

            Text {
              text: "Auto-Scrub Secrets"
              font.pixelSize: 12
              font.bold: true
              color: Commons.Color.foreground || "#e4e8f5"
            }

            Text {
              text: "Expire API keys, PATs, JWTs, PEM & Bearer tokens"
              font.pixelSize: 10
              color: Commons.Color.muted || "#8a93b0"
            }
          }

          Rectangle {
            id: autoScrubSwitch
            implicitWidth: 42
            implicitHeight: 22
            radius: 11
            color: root.autoScrubOn
              ? (Commons.Color.accent || "#9ece6a")
              : (Commons.Style.normalFill || "#2b3042")

            Rectangle {
              width: 16
              height: 16
              radius: 8
              anchors.verticalCenter: parent.verticalCenter
              x: root.autoScrubOn ? parent.width - width - 3 : 3
              color: Commons.Color.background || "#ffffff"
              Behavior on x { NumberAnimation { duration: 120 } }
            }

            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: root.runAction(["auto-scrub", "toggle"])
            }
          }
        }

        ColumnLayout {
          Layout.fillWidth: true
          spacing: 6

          Text {
            text: "Secret TTL"
            font.pixelSize: 11
            font.bold: true
            color: Commons.Color.muted || "#8a93b0"
          }

          RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Repeater {
              model: root.ttlOptions

              Rectangle {
                Layout.fillWidth: true
                implicitHeight: 26
                radius: 6
                readonly property bool selected: root.ttlSeconds === modelData.seconds
                color: selected
                  ? (Commons.Color.accent || "#7aa2f7")
                  : (Commons.Style.normalFill || "#202331")
                border.width: 1
                border.color: selected
                  ? (Commons.Color.accent || "#7aa2f7")
                  : (Commons.Style.normalBorderColor || "#2d3245")

                Text {
                  anchors.centerIn: parent
                  text: modelData.label
                  font.pixelSize: 11
                  font.bold: selected
                  color: selected
                    ? (Commons.Color.background || "#11131c")
                    : (Commons.Color.foreground || "#cfd6ea")
                }

                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: root.runAction(["set-ttl", String(modelData.seconds)])
                }
              }
            }
          }
        }

        RowLayout {
          Layout.fillWidth: true
          spacing: 8

          Rectangle {
            Layout.fillWidth: true
            implicitHeight: 34
            radius: 8
            color: Commons.Style.normalFill || "#232738"
            border.width: 1
            border.color: Commons.Style.normalBorderColor || "#32384e"

            Text {
              anchors.centerIn: parent
              text: "Scrub Now"
              font.pixelSize: 12
              font.bold: true
              color: Commons.Color.foreground || "#e4e8f5"
            }

            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: root.runAction(["scrub", "--immediate"])
            }
          }

          Rectangle {
            Layout.fillWidth: true
            implicitHeight: 34
            radius: 8
            color: Commons.Color.urgent || "#f7768e"

            Text {
              anchors.centerIn: parent
              text: "Wipe Now"
              font.pixelSize: 12
              font.bold: true
              color: Commons.Color.background || "#15161e"
            }

            MouseArea {
              anchors.fill: parent
              cursorShape: Qt.PointingHandCursor
              onClicked: {
                root.runAction(["purge"])
                root.popupOpen = false
              }
            }
          }
        }
      }
    }
  }
}

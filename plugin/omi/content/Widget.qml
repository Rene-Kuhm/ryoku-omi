pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Ryoku.PluginKit
import Ryoku.PluginKit.Singletons

Item {
    id: root

    property var pluginApi: null
    property string density: "full"
    property real s: 1
    property real widthBudget: 560
    property bool active: false

    readonly property var svc: pluginApi ? pluginApi.mainInstance : null
    readonly property var cfg: (pluginApi && pluginApi.pluginSettings) ? pluginApi.pluginSettings : ({})
    readonly property bool autoListen: cfg.autoListen !== false
    readonly property string stateKey: svc ? svc.state : "idle"
    readonly property bool isConnected: svc ? svc.connected : false
    readonly property bool isListening: stateKey === "listening"
    readonly property bool isBusy: stateKey === "transcribing" || stateKey === "thinking" || stateKey === "speaking"

    implicitWidth: Math.round(560 * s)
    implicitHeight: Math.round(480 * s)

    function stateLabel(st) {
        if (!root.isConnected) return "Desconectado";
        if (root.svc && !root.svc.ready && st === "idle") return "Cargando modelos...";
        if (st === "listening") return (root.svc && root.svc.followUpActive) ? "Te escucho (seguimiento)..." : "Escuchando...";
        if (st === "transcribing") return "Transcribiendo...";
        if (st === "thinking") return (root.svc && root.svc.brainMode === "fast") ? "Pensando..." : "Pensando en Gentle Shell...";
        if (st === "speaking") return "Hablando...";
        if (st === "error") return "Error";
        return (root.svc && root.svc.handsFree) ? "En espera ('Omi...')" : "Listo";
    }

    function stateColor(st) {
        if (!root.isConnected || st === "error") return Theme.sun;
        if (st === "listening") return Theme.brand;
        if (st === "thinking" || st === "transcribing") return Theme.gold;
        if (st === "speaking") return Theme.vermLit;
        return Theme.dim;
    }

    function maybeAutoListen() {
        if (!root.active || !root.svc)
            return;
        root.svc.refreshSessions();
        if (root.autoListen && root.svc.connected && (root.svc.state === "idle" || root.svc.state === "error")) {
            autoListenTimer.restart();
        }
    }

    Component.onCompleted: root.maybeAutoListen()

    onActiveChanged: {
        if (active) {
            root.maybeAutoListen();
        } else {
            autoListenTimer.stop();
        }
    }

    Connections {
        target: root.svc
        function onConnectedChanged() {
            if (root.svc && root.svc.connected)
                root.maybeAutoListen();
        }
    }

    Timer {
        id: autoListenTimer
        interval: 120
        repeat: false
        onTriggered: {
            if (root.active && root.svc && root.svc.connected && root.svc.state === "idle")
                root.svc.startListening();
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Math.round(12 * root.s)

        // Header row
        RowLayout {
            Layout.fillWidth: true
            spacing: Math.round(10 * root.s)

            MicroLabel {
                label: "OMI // VOZ LOCAL"
                s: root.s
            }

            Item { Layout.fillWidth: true }

            Rectangle {
                height: Math.round(22 * root.s)
                implicitWidth: statusText.implicitWidth + Math.round(18 * root.s)
                color: Qt.alpha(root.stateColor(root.stateKey), 0.16)
                border.width: 1
                border.color: Qt.alpha(root.stateColor(root.stateKey), 0.55)

                Text {
                    id: statusText
                    anchors.centerIn: parent
                    text: root.stateLabel(root.stateKey)
                    color: root.stateColor(root.stateKey)
                    font.family: Theme.mono
                    font.pixelSize: Math.round(10 * root.s)
                    font.weight: Font.DemiBold
                }
            }
        }

        // Voice waveform + primary controls card
        Card {
            Layout.fillWidth: true
            s: root.s
            eyebrow: root.isListening ? "Microfono activo" : "Estado de audio"

            WaveMeter {
                width: parent.width
                s: root.s * 1.15
                frac: root.isListening
                    ? Math.max(0.08, root.svc ? root.svc.level : 0)
                    : (root.isBusy ? 0.55 : 0.04)
            }

            RowLayout {
                width: parent.width
                spacing: Math.round(8 * root.s)

                // Primary action button
                Rectangle {
                    id: primaryBtn
                    Layout.fillWidth: true
                    height: Math.round(34 * root.s)
                    color: root.isListening
                        ? Theme.brand
                        : (root.isBusy ? Theme.sun : Theme.tileBg)
                    border.width: 1
                    border.color: root.isListening ? Theme.brand : Theme.border

                    Text {
                        anchors.centerIn: parent
                        text: root.isListening
                            ? "Detener y enviar"
                            : (root.isBusy ? "Cancelar" : "Escuchar")
                        color: (root.isListening || root.isBusy) ? "#ffffff" : Theme.bright
                        font.family: Theme.font
                        font.pixelSize: Math.round(12 * root.s)
                        font.weight: Font.DemiBold
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (!root.svc) return;
                            if (root.isListening)
                                root.svc.stopListening();
                            else if (root.isBusy)
                                root.svc.cancel();
                            else
                                root.svc.startListening();
                        }
                    }
                }

                // Hands-free wake word toggle
                Rectangle {
                    height: Math.round(34 * root.s)
                    implicitWidth: hfLabel.implicitWidth + Math.round(18 * root.s)
                    color: (root.svc && root.svc.handsFree) ? Theme.threadBg : Theme.tileBg
                    border.width: 1
                    border.color: (root.svc && root.svc.handsFree) ? Theme.brand : Theme.border

                    Text {
                        id: hfLabel
                        anchors.centerIn: parent
                        text: (root.svc && root.svc.handsFree) ? "Omi: Auto" : "Omi: Manual"
                        color: Theme.bright
                        font.family: Theme.mono
                        font.pixelSize: Math.round(10 * root.s)
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: if (root.svc) root.svc.setHandsFree(!root.svc.handsFree)
                    }
                }

                // Speak toggle
                Rectangle {
                    height: Math.round(34 * root.s)
                    implicitWidth: speakLabel.implicitWidth + Math.round(18 * root.s)
                    color: (root.svc && root.svc.speakReplies) ? Theme.threadBg : Theme.tileBg
                    border.width: 1
                    border.color: (root.svc && root.svc.speakReplies) ? Theme.brand : Theme.border

                    Text {
                        id: speakLabel
                        anchors.centerIn: parent
                        text: (root.svc && root.svc.speakReplies) ? "Voz: ON" : "Voz: OFF"
                        color: Theme.bright
                        font.family: Theme.mono
                        font.pixelSize: Math.round(10 * root.s)
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: if (root.svc) root.svc.setSpeak(!root.svc.speakReplies)
                    }
                }

                // Brain mode toggle (Fast+GS vs GS RPC vs GS New Tab)
                Rectangle {
                    height: Math.round(34 * root.s)
                    implicitWidth: modeLabel.implicitWidth + Math.round(18 * root.s)
                    color: (root.svc && root.svc.brainMode === "fast") ? Theme.threadBg : Theme.tileBg
                    border.width: 1
                    border.color: (root.svc && root.svc.brainMode === "fast") ? Theme.brand : Theme.border

                    Text {
                        id: modeLabel
                        anchors.centerIn: parent
                        text: {
                            const m = root.svc ? root.svc.brainMode : "fast";
                            if (m === "fast") return "Rapido+GS";
                            if (m === "new_tab") return "GS Tab";
                            return "GS RPC";
                        }
                        color: Theme.bright
                        font.family: Theme.mono
                        font.pixelSize: Math.round(10 * root.s)
                    }

                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            if (!root.svc) return;
                            const m = root.svc.brainMode;
                            const next = m === "fast" ? "rpc" : (m === "rpc" ? "new_tab" : "fast");
                            root.svc.setMode(next);
                        }
                    }
                }
            }
        }

        // Gentle Shell GPUI session selector
        RowLayout {
            Layout.fillWidth: true
            spacing: Math.round(6 * root.s)

            Text {
                text: "GENTLE SHELL:"
                color: Theme.dim
                font.family: Theme.mono
                font.pixelSize: Math.round(9.5 * root.s)
                font.weight: Font.DemiBold
            }

            Flickable {
                Layout.fillWidth: true
                height: Math.round(26 * root.s)
                contentWidth: sessRow.implicitWidth
                clip: true
                flickableDirection: Flickable.HorizontalFlick

                Row {
                    id: sessRow
                    spacing: Math.round(6 * root.s)

                    Repeater {
                        model: root.svc ? root.svc.sessions : []

                        delegate: Rectangle {
                            required property var modelData
                            readonly property bool selected: root.svc && root.svc.selectedSessionId === modelData.id

                            height: Math.round(24 * root.s)
                            implicitWidth: Math.min(Math.round(180 * root.s), sessText.implicitWidth + Math.round(14 * root.s))
                            color: selected ? Theme.threadBg : Theme.tileBg
                            border.width: 1
                            border.color: selected ? Theme.brand : Theme.border

                            Text {
                                id: sessText
                                anchors.centerIn: parent
                                width: Math.min(implicitWidth, parent.width - Math.round(10 * root.s))
                                elide: Text.ElideRight
                                text: String(modelData.title || modelData.id)
                                color: selected ? Theme.bright : Theme.dim
                                font.family: Theme.font
                                font.pixelSize: Math.round(10.5 * root.s)
                            }

                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: if (root.svc) root.svc.setSession(modelData.id)
                            }
                        }
                    }
                }
            }

            Rectangle {
                height: Math.round(24 * root.s)
                width: Math.round(26 * root.s)
                color: Theme.tileBg
                border.width: 1
                border.color: Theme.border

                Text {
                    anchors.centerIn: parent
                    text: "↻"
                    color: Theme.bright
                    font.pixelSize: Math.round(12 * root.s)
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: if (root.svc) root.svc.refreshSessions()
                }
            }
        }

        // Live captions & transcript
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: Theme.panelBot
            border.width: 1
            border.color: Theme.border
            clip: true

            Flickable {
                id: transcriptView
                anchors.fill: parent
                anchors.margins: Math.round(10 * root.s)
                contentHeight: transcriptCol.implicitHeight
                clip: true

                onContentHeightChanged: {
                    if (contentHeight > height)
                        contentY = contentHeight - height;
                }

                Column {
                    id: transcriptCol
                    width: transcriptView.width
                    spacing: Math.round(8 * root.s)

                    Text {
                        visible: (root.svc && root.svc.errorMessage.length > 0)
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: root.svc ? ("Error: " + root.svc.errorMessage) : ""
                        color: Theme.sun
                        font.family: Theme.mono
                        font.pixelSize: Math.round(10.5 * root.s)
                    }

                    Text {
                        visible: (!root.svc || (root.svc.history.length === 0 && root.svc.partialReply.length === 0))
                        width: parent.width
                        wrapMode: Text.WordWrap
                        text: "Di 'Omi, cambia al escritorio 2', 'Omi, pausa la musica' o preguntale algo a Gentle Shell sin tocar ningun boton."
                        color: Theme.dim
                        font.family: Theme.font
                        font.pixelSize: Math.round(11.5 * root.s)
                    }

                    Repeater {
                        model: root.svc ? root.svc.history : []

                        delegate: Column {
                            required property var modelData
                            width: transcriptCol.width
                            spacing: Math.round(2 * root.s)

                            Text {
                                text: modelData.role === "user" ? "TU" : "OMI"
                                color: modelData.role === "user" ? Theme.brand : Theme.gold
                                font.family: Theme.mono
                                font.pixelSize: Math.round(9 * root.s)
                                font.weight: Font.DemiBold
                            }

                            Text {
                                width: parent.width
                                wrapMode: Text.WordWrap
                                text: String(modelData.text || "")
                                color: Theme.bright
                                font.family: Theme.font
                                font.pixelSize: Math.round(11.5 * root.s)
                            }
                        }
                    }

                    Column {
                        visible: root.svc && root.svc.partialReply.length > 0
                        width: parent.width
                        spacing: Math.round(2 * root.s)

                        Text {
                            text: "OMI (EN VIVO)"
                            color: Theme.gold
                            font.family: Theme.mono
                            font.pixelSize: Math.round(9 * root.s)
                            font.weight: Font.DemiBold
                        }

                        Text {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            text: root.svc ? root.svc.partialReply : ""
                            color: Theme.bright
                            font.family: Theme.font
                            font.pixelSize: Math.round(11.5 * root.s)
                        }
                    }
                }
            }
        }

        // Manual text input fallback
        RowLayout {
            Layout.fillWidth: true
            spacing: Math.round(8 * root.s)

            Rectangle {
                Layout.fillWidth: true
                height: Math.round(32 * root.s)
                color: Theme.tileBg
                border.width: 1
                border.color: promptInput.activeFocus ? Theme.brand : Theme.border

                TextInput {
                    id: promptInput
                    anchors.fill: parent
                    anchors.margins: Math.round(8 * root.s)
                    verticalAlignment: TextInput.AlignVCenter
                    color: Theme.bright
                    selectionColor: Theme.brand
                    font.family: Theme.font
                    font.pixelSize: Math.round(11.5 * root.s)
                    clip: true

                    Keys.onReturnPressed: {
                        if (root.svc && text.trim().length > 0) {
                            root.svc.sendText(text);
                            text = "";
                        }
                    }

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        visible: promptInput.text.length === 0
                        text: "Escribe un comando o consulta y presiona Enter..."
                        color: Theme.dim
                        font: promptInput.font
                    }
                }
            }

            Rectangle {
                height: Math.round(32 * root.s)
                implicitWidth: Math.round(68 * root.s)
                color: Theme.brand

                Text {
                    anchors.centerIn: parent
                    text: "Enviar"
                    color: "#ffffff"
                    font.family: Theme.font
                    font.pixelSize: Math.round(11.5 * root.s)
                    font.weight: Font.DemiBold
                }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (root.svc && promptInput.text.trim().length > 0) {
                            root.svc.sendText(promptInput.text);
                            promptInput.text = "";
                        }
                    }
                }
            }
        }
    }
}

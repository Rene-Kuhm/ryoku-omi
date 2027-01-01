pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io

// Persistent service for the Omi voice assistant plugin.
// Outlives popout close so the IPC event stream and active turns stay alive.
QtObject {
    id: root

    property var pluginApi: null

    readonly property string ctlBin: "/home/tecnodespegue/Projects/ryoku-omi/daemon/.venv/bin/omi-ctl"

    property bool connected: false
    property string state: "idle"
    property real level: 0.0
    property string partialReply: ""
    property string lastUserText: ""
    property string lastAssistantText: ""
    property string errorMessage: ""
    property string brainMode: "fast"
    property string selectedSessionId: ""
    property bool speakReplies: true
    property bool handsFree: true
    property bool followUpActive: false
    property bool ready: false
    property var sessions: []
    property var history: []

    function applySnapshot(snap) {
        if (!snap)
            return;
        root.connected = true;
        if (snap.state !== undefined)
            root.state = String(snap.state);
        if (snap.level !== undefined)
            root.level = Number(snap.level) || 0.0;
        if (snap.partial_reply !== undefined)
            root.partialReply = String(snap.partial_reply || "");
        if (snap.last_user_text !== undefined)
            root.lastUserText = String(snap.last_user_text || "");
        if (snap.last_assistant_text !== undefined)
            root.lastAssistantText = String(snap.last_assistant_text || "");
        if (snap.error_message !== undefined)
            root.errorMessage = String(snap.error_message || "");
        if (snap.brain_mode !== undefined)
            root.brainMode = String(snap.brain_mode || "rpc");
        root.selectedSessionId = snap.selected_session_id ? String(snap.selected_session_id) : "";
        if (snap.speak_replies !== undefined)
            root.speakReplies = !!snap.speak_replies;
        if (snap.hands_free !== undefined)
            root.handsFree = !!snap.hands_free;
        if (snap.follow_up_active !== undefined)
            root.followUpActive = !!snap.follow_up_active;
        if (snap.ready !== undefined)
            root.ready = !!snap.ready;
        if (Array.isArray(snap.sessions))
            root.sessions = snap.sessions;
        if (Array.isArray(snap.history))
            root.history = snap.history;
    }

    function handleEventLine(rawLine) {
        const line = String(rawLine || "").trim();
        if (!line)
            return;
        let msg = null;
        try {
            msg = JSON.parse(line);
        } catch (e) {
            return;
        }
        if (!msg || typeof msg !== "object")
            return;

        if (msg.ok === false && !msg.type) {
            root.connected = false;
            root.errorMessage = String(msg.error || "Daemon no disponible");
            return;
        }

        if (msg.type === "snapshot") {
            root.applySnapshot(msg.snapshot);
            return;
        }
        if (msg.type === "level") {
            root.level = Number(msg.level) || 0.0;
            return;
        }
        if (msg.type === "delta") {
            root.partialReply = String(msg.text || "");
            return;
        }
        if (msg.type === "sessions") {
            if (Array.isArray(msg.sessions))
                root.sessions = msg.sessions;
            if (msg.selected_session_id !== undefined)
                root.selectedSessionId = msg.selected_session_id ? String(msg.selected_session_id) : "";
            return;
        }
        if (msg.type === "transcript") {
            const role = String(msg.role || "assistant");
            const text = String(msg.text || "");
            if (role === "user")
                root.lastUserText = text;
            else if (role === "assistant")
                root.lastAssistantText = text;
            const next = root.history.slice();
            next.push({ role: role, text: text, source: String(msg.source || "voice") });
            root.history = next.slice(-12);
        }
    }

    function runCtl(args) {
        Quickshell.execDetached([root.ctlBin].concat(args));
    }

    function toggleListening() { root.runCtl(["toggle"]); }
    function startListening() { root.runCtl(["listen"]); }
    function stopListening() { root.runCtl(["stop"]); }
    function cancel() { root.runCtl(["cancel"]); }
    function refreshSessions() { root.runCtl(["sessions"]); }

    function sendText(text) {
        const clean = String(text || "").trim();
        if (!clean)
            return;
        root.runCtl(["send", clean]);
    }

    function setSession(sessionId) {
        root.runCtl(["set-session", sessionId && sessionId.length ? sessionId : "auto"]);
    }

    function setMode(mode) {
        root.runCtl(["set-mode", mode]);
    }

    function setSpeak(enabled) {
        root.runCtl(["set-speak", enabled ? "on" : "off"]);
    }

    function setHandsFree(enabled) {
        root.runCtl(["set-hands-free", enabled ? "on" : "off"]);
    }

    property Process eventStream: Process {
        id: stream
        command: [root.ctlBin, "events"]
        running: true
        stdout: SplitParser {
            onRead: line => root.handleEventLine(line)
        }
        onExited: {
            root.connected = false;
            reconnectTimer.restart();
        }
    }

    property Timer reconnectTimer: Timer {
        interval: 2000
        repeat: false
        onTriggered: {
            if (!stream.running)
                stream.running = true;
        }
    }
}

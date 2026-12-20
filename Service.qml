import QtQuick
import Quickshell.Io
import Quickshell.Services.Pipewire
import "Status.js" as Status

// One service per shell, not per monitor. Inspect the graph only on request.
// Never bind a recording stream or return a sender-supplied description.
Item {
    IpcHandler {
        target: "alexbic.remote-mic"

        function status(): string {
            const ready = Pipewire.ready
            return JSON.stringify(Status.snapshot(ready,
                ready ? Pipewire.nodes.values : [],
                ready ? Pipewire.defaultAudioSource : null))
        }
    }
}

import QtQuick

Item {
    id: wrap
    width: 340
    height: 440

    property url sceneSource: ""
    property int loaderStatus: loader.status
    property string loaderError: ""
    readonly property Item sceneRoot: loader.item

    signal sceneReady()
    signal sceneError(string message)

    Loader {
        id: loader
        anchors.fill: parent
        asynchronous: true
        active: wrap.sceneSource.toString() !== ""
        source: wrap.sceneSource
        onStatusChanged: {
            if (status === Loader.Ready) {
                wrap.loaderError = ""
                wrap.sceneReady()
            } else if (status === Loader.Error) {
                var msg = sourceComponent ? sourceComponent.errorString() : "3D scene failed to load"
                wrap.loaderError = msg
                wrap.sceneError(msg)
            }
        }
    }
}

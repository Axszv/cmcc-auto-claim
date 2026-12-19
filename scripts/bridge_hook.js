const Java = require('frida-java-bridge').default;

Java.perform(function () {
    try {
        var WVA = Java.use('android.webkit.WebView');
        WVA.addJavascriptInterface.overloads.forEach(function (ov) {
            ov.implementation = function () {
                try {
                    console.log('[bridge] addJavascriptInterface name=' + arguments[0] + ' cls=' + arguments[1].getClass().getName());
                } catch (e) {}
                return ov.call(this, ...arguments);
            };
        });
        console.log('[bridge-hook] installed');
    } catch (e) {
        console.log('[bridge-hook] err ' + e);
    }
});

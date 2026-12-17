const Java = require('frida-java-bridge').default;

Java.perform(function () {
    console.log('[hook] loaded frida17');

    try {
        var CM = Java.use('android.webkit.CookieManager');
        CM.setCookie.overloads.forEach(function (ov) {
            ov.implementation = function () {
                console.log('[CookieManager.setCookie] ' + Array.prototype.join.call(arguments, ' || '));
                return ov.call(this, ...arguments);
            };
        });
        CM.getCookie.overloads.forEach(function (ov) {
            ov.implementation = function () {
                var r = ov.call(this, ...arguments);
                console.log('[CookieManager.getCookie] ' + Array.prototype.join.call(arguments, ' || ') + ' => ' + r);
                return r;
            };
        });
        console.log('[hook] CookieManager hooked');
    } catch (e) {
        console.log('[hook] CookieManager err ' + e);
    }

    try {
        var LDB = Java.use('com.cmccit.basemodule.bridge.LoginDataBridge');
        ['getCookie', 'getPhoneNumber', 'isLoginState'].forEach(function (m) {
            if (LDB[m] && LDB[m].overloads) {
                LDB[m].overloads.forEach(function (ov) {
                    ov.implementation = function () {
                        var r = ov.call(this, ...arguments);
                        console.log('[LoginDataBridge.' + m + '] => ' + r);
                        return r;
                    };
                });
            }
        });
        console.log('[hook] LoginDataBridge hooked');
    } catch (e) {
        console.log('[hook] LoginDataBridge err ' + e);
    }
});

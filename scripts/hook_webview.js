Java.perform(function () {
    console.log('[hook] loaded');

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
        CM.removeAllCookies.overloads.forEach(function (ov) {
            ov.implementation = function () {
                console.log('[CookieManager.removeAllCookies]');
                return ov.call(this, ...arguments);
            };
        });
    } catch (e) {
        console.log('[hook] CookieManager err ' + e);
    }

    try {
        var WV = Java.use('android.webkit.WebView');
        WV.loadUrl.overloads.forEach(function (ov) {
            ov.implementation = function () {
                console.log('[WebView.loadUrl] ' + Array.prototype.join.call(arguments, ' || '));
                return ov.call(this, ...arguments);
            };
        });
    } catch (e) {
        console.log('[hook] WebView err ' + e);
    }

    try {
        var WVC = Java.use('android.webkit.WebViewClient');
        WVC.shouldOverrideUrlLoading.overloads.forEach(function (ov) {
            ov.implementation = function () {
                console.log('[WebViewClient.shouldOverrideUrlLoading] ' + Array.prototype.join.call(arguments, ' || '));
                return ov.call(this, ...arguments);
            };
        });
    } catch (e) {
        console.log('[hook] WebViewClient err ' + e);
    }
});

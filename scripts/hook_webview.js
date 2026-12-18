const Java = require('frida-java-bridge').default;
var WV_INSTANCE = null;
var LAST_URL = '';
var PENDING_JS = '';
var JS_RESULT = '';
var UiRunnable = null;
var JsCallback = null;

const PHONE = '13681128743';
const COOKIE = 'JSESSIONID=7c0d0a52-8999-40ae-a5cd-c80ecc985a97; UID=mhrzf02f96d84eeeaebaa15c6c59d2f9; Comment=SessionServer-unity; Path=/;HTTPOnly; ticketID=POD9; Secure';

function hookGetter(clsName) {
    try {
        var C = Java.use(clsName);
        var bools = ['isLoginState'];
        bools.forEach(function (m) {
            if (C[m] && C[m].overloads) {
                C[m].overloads.forEach(function (ov) {
                    ov.implementation = function () {
                        console.log('[' + clsName + '.' + m + '] => true');
                        return true;
                    };
                });
            }
        });
        var strs = {
            getCookie: COOKIE,
            getPhoneNumber: PHONE,
            getMainPhoneNumber: PHONE,
            getUserName: PHONE,
            getLoginTime: '2026-12-17 22:50:00',
            getUserLevel: '5',
            getUserState: '1',
            getUserBegin: '20140401103038',
            getUuid: '00000000-0000-0000-0000-000000000000'
        };
        Object.keys(strs).forEach(function (m) {
            if (C[m] && C[m].overloads) {
                C[m].overloads.forEach(function (ov) {
                    ov.implementation = function () {
                        console.log('[' + clsName + '.' + m + '] => fake');
                        return strs[m];
                    };
                });
            }
        });
        var ints = { getLoginType: 1, getRealLoginType: 1, getLoginLevel: 1 };
        Object.keys(ints).forEach(function (m) {
            if (C[m] && C[m].overloads) {
                C[m].overloads.forEach(function (ov) {
                    ov.implementation = function () {
                        return ints[m];
                    };
                });
            }
        });
        console.log('[hook] getters patched ' + clsName);
    } catch (e) {
        console.log('[hook] getter err ' + clsName + ': ' + e);
    }
}

Java.perform(function () {
    console.log('[hook] loaded frida17 spawn');
    hookGetter('com.cmccit.basemodule.bridge.LoginDataBridge');
    hookGetter('com.cmccit.basemodule.LoginDataImp');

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
        UiRunnable = Java.registerClass({
            name: 'com.frida.WebJsRunnable',
            implements: [Java.use('java.lang.Runnable')],
            methods: {
                run: function () {
                    try {
                        if (WV_INSTANCE && PENDING_JS) {
                            WV_INSTANCE.evaluateJavascript(PENDING_JS, JsCallback.$new());
                        }
                    } catch (e) {
                        console.log('[ui-js] err ' + e);
                    }
                }
            }
        });
        console.log('[hook] ui runnable registered');
    } catch (e) {
        console.log('[hook] ui runnable err ' + e);
    }

    try {
        JsCallback = Java.registerClass({
            name: 'com.frida.JsResultCallback',
            implements: [Java.use('android.webkit.ValueCallback')],
            methods: {
                onReceiveValue: function (value) {
                    JS_RESULT = String(value);
                }
            }
        });
        console.log('[hook] js callback registered');
    } catch (e) {
        console.log('[hook] js callback err ' + e);
    }

    var chooseTimer = setInterval(function () {
        if (WV_INSTANCE) {
            clearInterval(chooseTimer);
            return;
        }
        try {
            Java.choose('android.webkit.WebView', {
                onMatch: function (inst) {
                    if (!WV_INSTANCE) {
                        WV_INSTANCE = inst;
                        try {
                            LAST_URL = inst.getUrl();
                        } catch (e) {}
                        console.log('[hook] captured WebView ' + LAST_URL);
                    }
                },
                onComplete: function () {}
            });
        } catch (e) {
            console.log('[hook] choose WebView err ' + e);
        }
    }, 3000);

    setTimeout(function () {
        try {
            Java.choose('com.mc10086.cmcc.base.StartPageActivity', {
                onMatch: function (inst) {
                    console.log('[hook] found StartPageActivity, calling startHomeActivity');
                    try {
                        inst.startHomeActivity();
                        console.log('[hook] startHomeActivity called');
                    } catch (e) {
                        console.log('[hook] startHomeActivity err ' + e);
                    }
                    try {
                        var Intent = Java.use('android.content.Intent');
                        var Bundle = Java.use('android.os.Bundle');
                        var intent = Intent.$new();
                        intent.setClassName('com.greenpoint.android.mc10086.activity', 'com.cmccit.webview.ac.CommonHtml5Activity');
                        var b = Bundle.$new();
                        b.putString('url', 'https://dev.coc.10086.cn/coc/web6/ageFeedbackV2/?pageId=1879720710683729920&channelId=P00000001090&iteration=t');
                        intent.putExtra('bundle', b);
                        intent.addFlags(268435456);
                        inst.startActivity(intent);
                        console.log('[hook] started CommonHtml5Activity');
                    } catch (e) {
                        console.log('[hook] start H5 err ' + e);
                    }
                },
                onComplete: function () {
                    console.log('[hook] choose complete');
                }
            });
        } catch (e) {
            console.log('[hook] choose err ' + e);
        }
    }, 2000);

    var dumpCount = 0;
    var dumpTimer = setInterval(function () {
        dumpCount += 1;
        try {
            var CM = Java.use('android.webkit.CookieManager');
            var cm = CM.getInstance();
            console.log('[cookie-dump ' + dumpCount + '] dev.coc=' + cm.getCookie('https://dev.coc.10086.cn'));
            console.log('[cookie-dump ' + dumpCount + '] clientaccess=' + cm.getCookie('https://clientaccess.10086.cn'));
        } catch (e) {
            console.log('[cookie-dump] err ' + e);
        }
        if (dumpCount >= 8) {
            clearInterval(dumpTimer);
        }
    }, 8000);
});

rpc.exports = {
    js: function (code) {
        if (!WV_INSTANCE) return 'no-webview';
        PENDING_JS = code;
        JS_RESULT = '';
        try {
            var Handler = Java.use('android.os.Handler');
            var Looper = Java.use('android.os.Looper');
            var h = Handler.$new(Looper.getMainLooper());
            h.post(UiRunnable.$new());
            return 'posted';
        } catch (e) {
            return 'err ' + e;
        }
    },
    result: function () {
        return JS_RESULT;
    },
    title: function () {
        try {
            return WV_INSTANCE ? WV_INSTANCE.getTitle() : 'no-webview';
        } catch (e) {
            return 'err ' + e;
        }
    },
    url: function () {
        try {
            return WV_INSTANCE ? WV_INSTANCE.getUrl() : LAST_URL;
        } catch (e) {
            return 'err ' + e;
        }
    },
    cookies: function (url) {
        try {
            return Java.use('android.webkit.CookieManager').getInstance().getCookie(url);
        } catch (e) {
            return 'err ' + e;
        }
    }
};

const Java = require('frida-java-bridge').default;
var WV_INSTANCE = null;
var WVS = [];
var LAST_URL = '';
var PENDING_JS = '';
var JS_RESULT = '';
var UiRunnable = null;
var JsCallback = null;
var USER_TOKEN = '';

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
                if (r && String(r).indexOf('User-Token=') >= 0) {
                    var m = String(r).match(/User-Token=([^;]+)/);
                    if (m && m[1] && m[1] !== USER_TOKEN) {
                        USER_TOKEN = m[1];
                        console.log('[hook] captured User-Token ' + USER_TOKEN);
                    }
                }
                console.log('[CookieManager.getCookie] ' + Array.prototype.join.call(arguments, ' || ') + ' => ' + r);
                return r;
            };
        });
        console.log('[hook] CookieManager hooked');
    } catch (e) {
        console.log('[hook] CookieManager err ' + e);
    }

    try {
        setTimeout(function () {
            Java.perform(function () {
                try {
                    var pf = Java.use('android.webkit.WebView').class.getDeclaredField('mProvider');
                    pf.setAccessible(true);
                    Java.choose('android.webkit.WebView', {
                        onMatch: function (w) {
                            try {
                                var provider = pf.get(w);
                                if (!provider) return;
                                var fs = provider.getClass().getDeclaredFields();
                                var names = [];
                                for (var k = 0; k < fs.length; k++) names.push(fs[k].getName());
                                console.log('[bridge] provider fields ' + names.join(','));
                                names.forEach(function (fn) {
                                    try {
                                        var f = provider.getClass().getDeclaredField(fn);
                                        f.setAccessible(true);
                                        var v = f.get(provider);
                                        if (v && v.getClass && String(v.getClass().getName()).indexOf('AwContents') >= 0) {
                                            var af = v.getClass().getDeclaredFields();
                                            var an = [];
                                            for (var q = 0; q < af.length; q++) an.push(af[q].getName());
                                            console.log('[bridge] AwContents fields ' + an.join(','));
                                            an.forEach(function (afn) {
                                                try {
                                                    var vf = v.getClass().getDeclaredField(afn);
                                                    vf.setAccessible(true);
                                                    var vv = vf.get(v);
                                                    if (vv && vv.entrySet) {
                                                        var it = vv.entrySet().iterator();
                                                        while (it.hasNext()) {
                                                            var e = it.next();
                                                            console.log('[bridge] AwContents map ' + afn + ' key=' + e.getKey() + ' cls=' + (e.getValue() ? e.getValue().getClass().getName() : 'null'));
                                                        }
                                                    }
                                                } catch (e) {}
                                            });
                                        }
                                    } catch (e) {}
                                });
                            } catch (e) {}
                        },
                        onComplete: function () {}
                    });
                } catch (e) {
                    console.log('[bridge] dump err ' + e);
                }
            });
        }, 5000);
    } catch (e) {}

    try {
        var WVA = Java.use('android.webkit.WebView');
        WVA.addJavascriptInterface.overloads.forEach(function (ov) {
            ov.implementation = function () {
                try {
                    console.log('[hook] addJavascriptInterface ' + arguments[0] + ' ' + arguments[1].getClass().getName());
                } catch (e) {}
                return ov.call(this, ...arguments);
            };
        });
        console.log('[hook] addJavascriptInterface hooked');
    } catch (e) {
        console.log('[hook] addJavascriptInterface err ' + e);
    }

    try {
        var YIMP = Java.use('com.mc10086.cmcc.core.jssdk.privacy.YinSiImp');
        YIMP.getUserInfo.overloads.forEach(function (ov) {
            ov.implementation = function (s) {
                console.log('[hook] YinSiImp.getUserInfo ' + String(s).slice(0, 300));
                return ov.call(this, s);
            };
        });
        console.log('[hook] YinSiImp hooked');
    } catch (e) {
        console.log('[hook] YinSiImp err ' + e);
    }

    try {
        var UI = Java.use('com.mc10086.cmcc.core.jssdk.privacy.user.YinSiUserInfo');
        UI.getUserInfo.overloads.forEach(function (ov) {
            ov.implementation = function () {
                var r = ov.call(this);
                console.log('[hook] YinSiUserInfo.getUserInfo called token=' + USER_TOKEN);
                try {
                    var cls = Java.use('com.cmccit.webview.bean.user.UserInfoRes');
                    var obj = Java.cast(r, cls);
                    var methods = obj.getClass().getDeclaredMethods();
                    var names = [];
                    for (var i = 0; i < methods.length; i++) names.push(methods[i].getName());
                    console.log('[hook] UserInfoRes methods ' + names.join(','));
                    var fields = obj.getClass().getDeclaredFields();
                    var fnames = [];
                    for (var j = 0; j < fields.length; j++) fnames.push(fields[j].getName());
                    console.log('[hook] UserInfoRes fields ' + fnames.join(','));
                    ['setToken', 'setTokenId', 'setAccessToken', 'setPhoneNumber', 'setPhoneNum', 'setCid', 'setClientID'].forEach(function (mn) {
                        try {
                            if (obj[mn]) {
                                var val = (mn.indexOf('Token') >= 0) ? USER_TOKEN : PHONE;
                                obj[mn](val);
                                console.log('[hook] set ' + mn + ' ' + val);
                            }
                        } catch (e) {}
                    });
                } catch (e) {
                    console.log('[hook] UserInfoRes cast err ' + e);
                }
                return r;
            };
        });
        console.log('[hook] YinSiUserInfo hooked');
    } catch (e) {
        console.log('[hook] YinSiUserInfo err ' + e);
    }

    try {
        UiRunnable = Java.registerClass({
            name: 'com.frida.WebJsRunnable',
            implements: [Java.use('java.lang.Runnable')],
            methods: {
                run: function () {
                    try {
                        if (WV_INSTANCE && PENDING_JS) {
                            var cur = null;
                            for (var i = 0; i < WVS.length; i++) {
                                if (WVS[i].inst === WV_INSTANCE) { cur = WVS[i]; break; }
                            }
                            if (cur && cur.cls && cur.cls.indexOf('tencent') >= 0) {
                                WV_INSTANCE.loadUrl('javascript:' + PENDING_JS);
                            } else if (JsCallback) {
                                WV_INSTANCE.evaluateJavascript(PENDING_JS, JsCallback.$new());
                            } else {
                                WV_INSTANCE.loadUrl('javascript:' + PENDING_JS);
                            }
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
            ['android.webkit.WebView', 'com.tencent.smtt.sdk.WebView'].forEach(function (cls) {
                Java.choose(cls, {
                    onMatch: function (inst) {
                        var u = '';
                        try { u = String(inst.getUrl() || ''); } catch (e) {}
                        var found = false;
                        for (var i = 0; i < WVS.length; i++) {
                            if (WVS[i].inst === inst) { found = true; break; }
                        }
                        if (!found) {
                            WVS.push({ inst: inst, url: u, cls: cls });
                            console.log('[hook] ' + cls + '[' + (WVS.length - 1) + '] ' + u);
                        }
                        if (!WV_INSTANCE) {
                            WV_INSTANCE = inst;
                            LAST_URL = u;
                        }
                    },
                    onComplete: function () {}
                });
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
                        b.putString('url', 'https://dev.coc.10086.cn/coc/web6/ageFeedbackV2Yk/?pageId=1942831183737307136&channelId=P00000128720');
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
    setCookies: function (obj) {
        var total = 0;
        var mgrs = [];
        try { mgrs.push(['webkit', Java.use('android.webkit.CookieManager').getInstance()]); } catch (e) {}
        try { mgrs.push(['x5', Java.use('com.tencent.smtt.sdk.CookieManager').getInstance()]); } catch (e) {}
        mgrs.forEach(function (pair) {
            var tag = pair[0];
            var cm = pair[1];
            Object.keys(obj || {}).forEach(function (u) {
                var raw = String(obj[u] || '');
                raw.split(';').forEach(function (part) {
                    part = part.trim();
                    if (!part) return;
                    try { cm.setCookie(u, part); total += 1; } catch (e) { console.log('[rpc] ' + tag + ' setCookie err ' + e); }
                });
                console.log('[rpc] injected ' + tag + ' cookies for ' + u + ' len=' + raw.length);
            });
            try { cm.flush(); } catch (e) {}
        });
        return 'set ' + total + ' mgrs=' + mgrs.map(function (p) { return p[0]; }).join(',');
    },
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
    selectx5: function () {
        for (var i = 0; i < WVS.length; i++) {
            if (WVS[i].cls && WVS[i].cls.indexOf('tencent') >= 0) {
                WV_INSTANCE = WVS[i].inst;
                LAST_URL = WVS[i].url;
                return 'selected X5';
            }
        }
        return 'no X5';
    },
    select: function (part) {
        for (var i = WVS.length - 1; i >= 0; i--) {
            if (WVS[i].url && WVS[i].url.indexOf(part) >= 0) {
                WV_INSTANCE = WVS[i].inst;
                LAST_URL = WVS[i].url;
                return 'selected ' + LAST_URL;
            }
        }
        return 'no-match ' + JSON.stringify(WVS.map(function (w) { return w.url; }));
    },
    urls: function () {
        return JSON.stringify(WVS.map(function (w) { return w.url; }));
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
            var parts = [];
            try {
                var a = Java.use('android.webkit.CookieManager').getInstance().getCookie(url);
                if (a) parts.push(String(a));
            } catch (e) {}
            try {
                var b = Java.use('com.tencent.smtt.sdk.CookieManager').getInstance().getCookie(url);
                if (b && parts.indexOf(String(b)) < 0) parts.push(String(b));
            } catch (e) {}
            return parts.join('; ');
        } catch (e) {
            return 'err ' + e;
        }
    }
};

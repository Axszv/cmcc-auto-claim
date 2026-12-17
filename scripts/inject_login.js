const Java = require('frida-java-bridge').default;

Java.perform(function () {
    console.log('[inject] start');
    try {
        var LDB = Java.use('com.cmccit.basemodule.bridge.LoginDataBridge');
        var inst = LDB.getInstance();
        var phone = '13691121203';
        var cookie = 'JSESSIONID=7c0d0a52-8999-40ae-a5cd-c80ecc985a97; UID=mhrzf02f96d84eeeaebaa15c6c59d2f9; Comment=SessionServer-unity; Path=/;HTTPOnly; ticketID=POD9; Secure';
        inst.setLoginState(true);
        inst.setPhoneNumber(phone);
        inst.setMainPhoneNumber(phone);
        inst.setUserName(phone);
        inst.setCookie(cookie);
        inst.setLoginTime('2026-12-17 22:36:00');
        inst.setLoginType(1);
        inst.setRealLoginType(1);
        console.log('[inject] done state=' + inst.isLoginState() + ' phone=' + inst.getPhoneNumber() + ' cookie=' + inst.getCookie());
    } catch (e) {
        console.log('[inject] err ' + e);
    }
});

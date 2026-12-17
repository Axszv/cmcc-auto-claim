const Java = require('frida-java-bridge').default;

Java.perform(function () {
    console.log('[inject] start');
    try {
        var LDB = Java.use('com.cmccit.basemodule.bridge.LoginDataBridge');
        var inst = LDB.getInstance();
        var phone = '13681128743';
        var cookie = 'JSESSIONID=d33b3a68-80d3-4265-a04f-963ccf870f29; UID=mhrz843a9a6642a6b111ca7f5abe7cb9; Comment=SessionServer-unity; Path=/;HTTPOnly; ticketID=ShanDong; Secure';
        inst.setLoginState(true);
        inst.setPhoneNumber(phone);
        inst.setMainPhoneNumber(phone);
        inst.setUserName(phone);
        inst.setCookie(cookie);
        inst.setLoginTime('2026-12-17 20:00:00');
        inst.setLoginType(1);
        inst.setRealLoginType(1);
        console.log('[inject] done state=' + inst.isLoginState() + ' phone=' + inst.getPhoneNumber() + ' cookie=' + inst.getCookie());
    } catch (e) {
        console.log('[inject] err ' + e);
    }
});

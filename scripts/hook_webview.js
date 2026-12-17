const Java = require('frida-java-bridge').default;

Java.perform(function () {
    console.log('[hook] loaded no-op frida17');
});

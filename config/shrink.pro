-dontobfuscate
-keepattributes *Annotation*,InnerClasses,EnclosingMethod,Signature,Exceptions
-keep class lite.ScenarioIcons { public static <methods>; }

-keep class * extends android.app.Activity { *; }
-keep class * extends android.app.Service { *; }
-keep class * extends android.content.ContentProvider { *; }
-keep class * extends android.content.BroadcastReceiver { *; }
-keep class * extends android.app.AppComponentFactory { *; }
-keep class * implements androidx.startup.Initializer { *; }
-keep class * extends android.view.View { public <init>(...); }
# Avoid rewriting coroutine atomics to sun.misc.Unsafe.
-keep,allowshrinking class kotlinx.coroutines.** { *; }
-keep class * implements kotlinx.coroutines.internal.MainDispatcherFactory { *; }
-keep class * implements kotlinx.coroutines.CoroutineExceptionHandler { *; }
-keepclassmembers class * implements android.os.Parcelable {
    public static final android.os.Parcelable$Creator CREATOR;
}
-keepclassmembers class * { native <methods>; }

-dontwarn java.lang.instrument.**
-dontwarn sun.misc.Signal
-dontwarn sun.misc.SignalHandler
-dontwarn sun.misc.Unsafe
-dontwarn libcore.io.Memory

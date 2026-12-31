import com.android.tools.smali.dexlib2.DexFileFactory;
import com.android.tools.smali.dexlib2.iface.MethodImplementation;
import com.android.tools.smali.dexlib2.iface.debug.DebugItem;
import com.android.tools.smali.dexlib2.iface.debug.LineNumber;
import com.android.tools.smali.dexlib2.rewriter.DexRewriter;
import com.android.tools.smali.dexlib2.rewriter.MethodImplementationRewriter;
import com.android.tools.smali.dexlib2.rewriter.Rewriter;
import com.android.tools.smali.dexlib2.rewriter.RewriterModule;
import com.android.tools.smali.dexlib2.rewriter.Rewriters;
import java.io.IOException;
import java.util.ArrayList;

class StripLines extends RewriterModule {
    @Override
    public Rewriter<MethodImplementation> getMethodImplementationRewriter(Rewriters rewriters) {
        return new MethodImplementationRewriter(rewriters) {
            @Override
            public MethodImplementation rewrite(MethodImplementation method) {
                return new RewrittenMethodImplementation(method) {
                    @Override
                    public Iterable<? extends DebugItem> getDebugItems() {
                        var items = new ArrayList<DebugItem>();
                        for (var item : method.getDebugItems()) {
                            if (!(item instanceof LineNumber)) items.add(item);
                        }
                        return items;
                    }
                };
            }
        };
    }

    public static void main(String[] paths) throws IOException {
        var rewriter = new DexRewriter(new StripLines()).getDexFileRewriter();
        for (var path : paths) {
            var dex = DexFileFactory.loadDexFile(path, null);
            DexFileFactory.writeDexFile(path, rewriter.rewrite(dex));
        }
    }
}

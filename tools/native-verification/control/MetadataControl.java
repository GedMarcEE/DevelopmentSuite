import com.guicedee.client.utils.Pair;

public final class MetadataControl {
    public static void main(String[] args) throws ReflectiveOperationException {
        var pair = new Pair<>("candidate", "native");
        // Read the method name at runtime so Native Image cannot infer the registration.
        var method = Pair.class.getMethod(args[0]);
        if (!"candidate".equals(method.invoke(pair))) {
            throw new IllegalStateException("The candidate Pair returned an unexpected value");
        }
        System.out.println("NATIVE_METADATA_CONTROL_OK");
    }
}

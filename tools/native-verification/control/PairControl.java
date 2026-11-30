import com.guicedee.client.utils.Pair;

public final class PairControl {
    public static void main(String[] args) {
        Pair<String, String> value = new Pair<>("candidate", "native");
        if (!"candidate".equals(value.getKey()) || !"native".equals(value.getValue())) {
            throw new IllegalStateException("The candidate Pair returned unexpected data");
        }
        System.out.println("NATIVE_PAIR_CONTROL_OK");
    }
}

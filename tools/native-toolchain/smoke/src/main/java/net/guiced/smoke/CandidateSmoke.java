package net.guiced.smoke;

import com.entityassist.enumerations.OrderByType;
import com.guicedee.activitymaster.fsdm.client.services.dto.PartyPhoneDTO;
import com.guicedee.client.utils.Pair;
import com.jwebmp.core.utilities.TextUtilities;

import java.util.UUID;

public final class CandidateSmoke {
    private CandidateSmoke() {
    }

    public static void main(String[] args) {
        var pair = new Pair<>("candidate", "Guiced");
        var title = TextUtilities.cleanAttributeName("native_image").strip();
        var direction = OrderByType.valueOf("ASC");
        var phone = new PartyPhoneDTO(
                UUID.fromString("00000000-0000-0000-0000-000000000001"),
                "BusinessTelephoneNumber", "+27115551234", null);

        if (!"candidate".equals(pair.getKey()) || !"Guiced".equals(pair.getValue())
                || !"Native Image".equals(title) || direction != OrderByType.ASC
                || !"+27115551234".equals(phone.number()) || !"".equals(phone.extension())) {
            throw new IllegalStateException("Candidate API smoke assertion failed");
        }

        System.out.println("CANDIDATE_SMOKE_OK Guiced JWebMP EntityAssist ActivityMaster");
    }
}

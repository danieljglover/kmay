package uk.kmay.media;

import org.json.*;
import org.junit.Test;
import static org.junit.Assert.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class DiscoveryTest {
    @Test public void trendingConfigIsTheUkServicesWithNetflixUkTopTen(){
        String segment=CatalogRepository.TRENDING.substring(CatalogRepository.TRENDING.lastIndexOf('/')+1);
        String[] config=new String(Base64.getDecoder().decode(segment),StandardCharsets.UTF_8).split(":",-1);
        List<String> services=new ArrayList<>();for(String[] s:CatalogRepository.SERVICES)services.add(s[0]);
        assertEquals(String.join(",",services),config[0]);
        assertEquals("GB",config[2]);
        assertEquals("0",config[4]);assertEquals("1",config[5]);assertEquals("GB",config[6]);
        // Catalog.url() needs android.net.Uri, so check the parts it is built from.
        CatalogRepository.Catalog top=CatalogRepository.topTen("series"),bbc=CatalogRepository.trending("bbc","movie","BBC iPlayer");
        assertEquals(CatalogRepository.TRENDING,top.base);assertEquals("series",top.type);assertEquals("netflix-top10-GB",top.id);assertFalse(top.skip);
        assertEquals("movie",bbc.type);assertEquals("bbc",bbc.id);
    }

    @Test public void interleaveAlternatesListsSkipsRepeatsAndFailures()throws Exception{
        List<JSONObject> shows=Arrays.asList(item("series","tt1"),item("series","tt2"),item("series","tt3"));
        List<JSONObject> films=Arrays.asList(item("movie","tt9"),item("series","tt2"));
        List<JSONObject> merged=CatalogRepository.interleave(Arrays.asList(shows,null,films),10);
        List<String> ids=new ArrayList<>();for(JSONObject m:merged)ids.add(m.getString("id"));
        assertEquals(Arrays.asList("tt1","tt9","tt2","tt3"),ids);
        assertEquals(2,CatalogRepository.interleave(Arrays.asList(shows,films),2).size());
        assertTrue(CatalogRepository.interleave(Arrays.asList(null,null),10).isEmpty());
    }

    static JSONObject item(String type,String id)throws JSONException{return new JSONObject().put("type",type).put("id",id).put("name",id);}
}

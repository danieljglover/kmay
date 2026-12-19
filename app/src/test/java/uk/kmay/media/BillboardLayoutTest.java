package uk.kmay.media;

import org.junit.Test;
import static org.junit.Assert.*;

public class BillboardLayoutTest {
    @Test public void compactBillboardLeavesRoomForOneRowAndAPeek(){
        int rail=BrowserScreen.cardHeight(false,true)+33;
        // Fire TV at 1080p is 540 dp tall; BlueStacks here is 600 dp.
        assertArrayEquals(new int[]{340,250},Billboard.heights(540,Billboard.TITLE,rail));
        assertArrayEquals(new int[]{340,300},Billboard.heights(600,Billboard.TITLE,rail));
        assertArrayEquals(new int[]{330,190},Billboard.heights(480,Billboard.TITLE,rail));
        // A very short screen still keeps a readable billboard.
        assertArrayEquals(new int[]{250,168},Billboard.heights(400,Billboard.TITLE,rail));
        for(int screen:new int[]{480,540,600,720}){int[] h=Billboard.heights(screen,Billboard.TITLE,rail);assertTrue(h[1]<h[0]);assertTrue(screen-h[1]>=Billboard.TITLE+rail||h[1]==168);}
    }
    @Test public void tilesUnderABillboardAreArtworkOnly(){
        assertEquals(175,BrowserScreen.cardHeight(false,true));assertEquals(143,BrowserScreen.cardHeight(true,true));
        assertEquals(236,BrowserScreen.cardHeight(false,false));assertEquals(211,BrowserScreen.cardHeight(true,false));
    }
    @Test public void trailersCoverTheirViewWithoutDistortion(){
        // A 16:9 trailer in the wide billboard is cropped top and bottom, never squashed.
        float[] wide=Trailer.crop(1000,400,1920,1080);assertEquals(1f,wide[0],1e-4);assertEquals(1.40625f,wide[1],1e-4);
        // A tall view crops the sides instead; either way the video's own aspect is kept.
        float[] tall=Trailer.crop(400,400,1920,1080);assertEquals(400*tall[0]/(400*tall[1]),1920/1080f,1e-4);assertEquals(1f,tall[1],1e-4);
        float[] exact=Trailer.crop(1920,1080,1920,1080);assertEquals(1f,exact[0],1e-4);assertEquals(1f,exact[1],1e-4);
    }
}

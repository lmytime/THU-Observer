#import <Cocoa/Cocoa.h>

static NSColor *Purple(void) {
    return [NSColor colorWithSRGBRed:0.43 green:0.12 blue:0.55 alpha:1];
}

@interface FlippedView : NSView
@end
@implementation FlippedView
- (BOOL)isFlipped { return YES; }
@end

@interface Panel : FlippedView
@property(copy) NSArray<NSNumber *> *dividers;
@end
@implementation Panel
- (void)drawRect:(NSRect)dirtyRect {
    NSBezierPath *outline = [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(self.bounds,0.5,0.5)
                                                           xRadius:12 yRadius:12];
    [NSColor.controlBackgroundColor setFill];
    [outline fill];
    [NSColor.separatorColor setStroke];
    outline.lineWidth = 0.6;
    [outline stroke];
    [NSColor.separatorColor setFill];
    for (NSNumber *divider in self.dividers) {
        NSRectFill(NSMakeRect(16,divider.doubleValue,self.bounds.size.width-32,0.5));
    }
}
@end

// Coordinates are in points, with the skyline measured from the bottom edge.
@interface ObservatorySky : NSView
@end
@implementation ObservatorySky
- (void)drawRect:(NSRect)dirtyRect {
    NSColor *horizon = [NSColor colorWithSRGBRed:0.62 green:0.32 blue:0.69 alpha:1];
    NSColor *night = [NSColor colorWithSRGBRed:0.18 green:0.08 blue:0.32 alpha:1];
    [[[NSGradient alloc] initWithStartingColor:night endingColor:horizon]
        drawInRect:self.bounds relativeCenterPosition:NSMakePoint(-0.83,0.86)];
    const NSPoint stars[] = {{166,108},{210,32},{234,93},{251,53},{293,99},{303,67},{344,102},
        {359,83},{378,117},{394,96},{417,110},{434,78},{452,99},{477,62},{487,112},
        {313,32},{267,114},{389,74},{327,78},{470,43},{200,83},{85,113},{136,95}};
    for (NSUInteger i=0;i<sizeof(stars)/sizeof(NSPoint);i++) {
        CGFloat r = (i%4==0) ? 1.1 : 0.7;
        [[NSColor colorWithWhite:1 alpha:0.4+0.12*(i%5)] setFill];
        [[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(stars[i].x-r,stars[i].y-r,2*r,2*r)] fill];
    }
    NSBezierPath *star = [NSBezierPath bezierPath];
    [star moveToPoint:NSMakePoint(328,106)];
    for (NSValue *point in @[[NSValue valueWithPoint:NSMakePoint(329,100)],
                             [NSValue valueWithPoint:NSMakePoint(334,99)],
                             [NSValue valueWithPoint:NSMakePoint(329,98)],
                             [NSValue valueWithPoint:NSMakePoint(328,92)],
                             [NSValue valueWithPoint:NSMakePoint(327,98)],
                             [NSValue valueWithPoint:NSMakePoint(322,99)],
                             [NSValue valueWithPoint:NSMakePoint(327,100)]]) {
        [star lineToPoint:point.pointValue];
    }
    [NSColor.whiteColor setFill];
    [star fill];
    NSPoint far[] = {{0,0},{0,9},{65,12},{115,7},{161,10},{192,8},{248,25},{265,21},
        {300,37},{331,31},{360,42},{401,28},{432,33},{475,55},{515,43},{515,0}};
    NSBezierPath *ridge = [NSBezierPath bezierPath];
    [ridge appendBezierPathWithPoints:far count:sizeof(far)/sizeof(NSPoint)];
    [[NSColor colorWithSRGBRed:0.34 green:0.18 blue:0.48 alpha:1] setFill];
    [ridge fill];
    NSColor *shadow = [NSColor colorWithSRGBRed:0.18 green:0.10 blue:0.31 alpha:1];
    [shadow setFill];
    NSPoint near[] = {{0,0},{0,4},{68,8},{130,3},{169,6},{216,3},{265,11},{303,9},
        {351,24},{387,29},{418,30},{455,21},{480,25},{515,35},{515,0}};
    ridge = [NSBezierPath bezierPath];
    [ridge appendBezierPathWithPoints:near count:sizeof(near)/sizeof(NSPoint)];
    [ridge fill];
    NSRectFill(NSMakeRect(356,23,26,16));
    NSRectFill(NSMakeRect(378,24,60,26));
    NSRectFill(NSMakeRect(433,22,14,11));
    [[NSColor colorWithSRGBRed:0.84 green:0.76 blue:0.99 alpha:1] setFill];
    NSBezierPath *dome = [NSBezierPath bezierPath];
    [dome appendBezierPathWithArcWithCenter:NSMakePoint(408,51) radius:30 startAngle:0 endAngle:180];
    [dome fill];
    NSRectFill(NSMakeRect(376,46,64,3));
    NSRectFill(NSMakeRect(354,38,24,2));
    [[NSColor colorWithSRGBRed:0.99 green:0.77 blue:0.52 alpha:1] setFill];
    for (int x = 384; x < 412; x+=8) NSRectFill(NSMakeRect(x,36,4,5));
    [shadow setStroke];
    NSBezierPath *slit = [NSBezierPath bezierPath];
    [slit moveToPoint:NSMakePoint(403,81)];
    [slit curveToPoint:NSMakePoint(390,50) controlPoint1:NSMakePoint(397,75) controlPoint2:NSMakePoint(390,65)];
    slit.lineWidth = 4;
    [slit stroke];
}
@end

@interface ConnectButton : NSButton
@end
@implementation ConnectButton
- (void)drawRect:(NSRect)dirtyRect {
    NSColor *fill = self.isHighlighted ? [Purple() blendedColorWithFraction:0.18 ofColor:NSColor.blackColor] : Purple();
    [[fill colorWithAlphaComponent:self.enabled ? 1 : 0.5] setFill];
    [[NSBezierPath bezierPathWithRoundedRect:self.bounds xRadius:9 yRadius:9] fill];
    NSDictionary *attrs = @{NSFontAttributeName:[NSFont systemFontOfSize:14 weight:NSFontWeightSemibold],
                            NSForegroundColorAttributeName:NSColor.whiteColor};
    NSSize size = [self.title sizeWithAttributes:attrs];
    [self.title drawAtPoint:NSMakePoint(round(NSMidX(self.bounds)-size.width/2),
                                        round(NSMidY(self.bounds)-size.height/2)) withAttributes:attrs];
}
@end

#import <Cocoa/Cocoa.h>
#import <Security/Authorization.h>
#import "Keychain.h"
#import "Appearance.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <poll.h>
#include <signal.h>
#include <unistd.h>

static NSString *const engine = @"/Library/PrivilegedHelperTools/org.thu-observer.client/start-session";
static NSString *L(NSString *en, NSString *zh) {
    return [NSLocale.preferredLanguages.firstObject hasPrefix:@"zh"] ? zh : en;
}

// Run off the main thread. Use the same scoped system resolver as other apps.
static BOOL portalUsesFakeIP(NSString *host) {
    struct addrinfo hints = {0}, *list = NULL;
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    if (!host.length || getaddrinfo(host.UTF8String, NULL, &hints, &list)) return NO;
    BOOL fake = NO;
    for (struct addrinfo *p = list; p; p = p->ai_next) {
        uint32_t ip = ntohl(((struct sockaddr_in *)p->ai_addr)->sin_addr.s_addr);
        if ((ip & 0xfffe0000u) == 0xc6120000u) { fake = YES; break; }
    }
    freeaddrinfo(list);
    return fake;
}

@interface Observer : NSObject <NSApplicationDelegate, NSWindowDelegate, NSTextFieldDelegate, NSURLSessionTaskDelegate>
@end

@implementation Observer {
    NSWindow *window;
    NSTextField *account, *secret, *password, *status;
    NSTextField *displayName, *server, *group, *domains, *dns, *website;
    NSButton *connect, *portal, *remember, *save, *add, *remove;
    NSPopUpButton *picker;
    NSMutableArray<NSDictionary *> *profiles;
    NSInteger selected;
    BOOL loading, dirty, loadedCredentials;
    NSTextView *details;
    FlippedView *body, *footer;
    Panel *advanced;
    NSScrollView *viewport, *logView;
    NSButton *advancedButton, *logButton, *recheck;
    NSTextField *indicator, *feedback, *protocolLabel;
    BOOL showSettings, showLog;
    NSURLSession *portalSession;
    NSString *lastFailure;
    FILE *worker;
    int workerFD;
    BOOL busy, stopping, quitting;
}
- (NSTextField *)label:(NSString *)text in:(NSView *)parent frame:(NSRect)frame size:(CGFloat)size bold:(BOOL)bold {
    NSTextField *label = [NSTextField labelWithString:text];
    label.frame = frame;
    label.font = [NSFont systemFontOfSize:size weight:bold ? NSFontWeightSemibold : NSFontWeightRegular];
    [parent addSubview:label];
    return label;
}
- (Panel *)panelAt:(CGFloat)y height:(CGFloat)height dividers:(NSArray *)dividers {
    Panel *panel = [[Panel alloc] initWithFrame:NSMakeRect(24,y,456,height)];
    panel.dividers = dividers;
    [body addSubview:panel];
    return panel;
}
- (NSTextField *)field:(NSString *)title in:(Panel *)parent row:(NSInteger)row masked:(BOOL)masked {
    CGFloat y = 42 * row;
    [self label:title in:parent frame:NSMakeRect(16,y+12,132,21) size:13 bold:NO];
    NSTextField *field = masked ? [NSSecureTextField new] : [NSTextField new];
    field.frame = NSMakeRect(148,y+10,292,23);
    field.bezeled = NO;
    field.drawsBackground = NO;
    field.font = [NSFont systemFontOfSize:14];
    field.alignment = NSTextAlignmentRight;
    field.cell.scrollable = YES;
    field.delegate = self;
    [field setAccessibilityLabel:title];
    [parent addSubview:field];
    return field;
}
- (NSButton *)button:(NSString *)title x:(CGFloat)x width:(CGFloat)width action:(SEL)action {
    NSButton *button = [NSButton buttonWithTitle:title target:self action:action];
    button.frame = NSMakeRect(x,20,width,32);
    [footer addSubview:button];
    return button;
}
- (NSButton *)disclosure:(NSString *)title action:(SEL)action {
    NSButton *button = [NSButton buttonWithTitle:title target:self action:action];
    button.bordered = NO;
    button.imagePosition = NSImageLeading;
    button.alignment = NSTextAlignmentLeft;
    button.font = [NSFont systemFontOfSize:13 weight:NSFontWeightMedium];
    [body addSubview:button];
    return button;
}
- (void)updateDisclosure:(NSButton *)button expanded:(BOOL)expanded {
    button.image = [NSImage imageWithSystemSymbolName:expanded ? @"chevron.down" : @"chevron.right" accessibilityDescription:nil];
    [button setAccessibilityValue:expanded ? L(@"Expanded",@"已展开") : L(@"Collapsed",@"已折叠")];
}
- (void)arrange {
    [self updateDisclosure:advancedButton expanded:showSettings];
    [self updateDisclosure:logButton expanded:showLog];
    advanced.hidden = protocolLabel.hidden = remove.hidden = !showSettings;
    logView.hidden = !showLog;
    save.hidden = busy || !(dirty || showSettings);
    portal.hidden = !portal.enabled;
    recheck.hidden = !portal.enabled;
    CGFloat y = 246;
    advancedButton.frame = NSMakeRect(27,y,230,28);
    y += 32;
    if (showSettings) {
        [advanced setFrameOrigin:NSMakePoint(24,y)];
        y += 260;
        protocolLabel.frame = NSMakeRect(28,y+4,286,20);
        remove.frame = NSMakeRect(352,y,130,26);
        y += 32;
    }
    logButton.frame = NSMakeRect(27,y,230,28);
    y += 32;
    if (showLog) {
        [logView setFrameOrigin:NSMakePoint(24,y)];
        y += 142;
    }
    [body setFrameSize:NSMakeSize(504,y+8)];
    CGFloat notice = 0;
    feedback.hidden = !feedback.stringValue.length;
    if (!feedback.hidden) {
        notice = ceil([feedback.cell cellSizeForBounds:NSMakeRect(0,0,452,1000)].height)+12;
        notice = MIN(notice,76);
        feedback.frame = NSMakeRect(26,6,452,notice-8);
    }
    CGFloat footerHeight = 72+notice;
    CGFloat fullHeight = 126 + body.frame.size.height + footerHeight;
    NSRect screen = (window.screen ?: NSScreen.mainScreen).visibleFrame;
    NSRect frame = window.frame;
    CGFloat top = NSMaxY(frame);
    frame.size.height = MIN(fullHeight,NSHeight(screen)-16);
    frame.origin.y = MAX(NSMinY(screen)+8,MIN(top,NSMaxY(screen)-8)-frame.size.height);
    [window setFrame:frame display:YES];
    viewport.frame = NSMakeRect(0,126,504,frame.size.height-126-footerHeight);
    footer.frame = NSMakeRect(0,frame.size.height-footerHeight,504,footerHeight);
    for (NSButton *button in @[portal,save,recheck,connect]) {
        [button setFrameOrigin:NSMakePoint(button.frame.origin.x,notice+(button==connect ? 16 : 20))];
    }
    if (save.hidden && portal.hidden) connect.frame = NSMakeRect(24,notice+16,456,40);
    else connect.frame = NSMakeRect(318,notice+16,162,40);
    [window recalculateKeyViewLoop];
}
- (void)toggleSettings:(id)sender {
    showSettings = !showSettings;
    if (!showSettings) [window makeFirstResponder:nil];
    [self arrange];
    if (showSettings) [body scrollRectToVisible:advanced.frame];
}
- (void)toggleLog:(id)sender {
    showLog = !showLog;
    [self arrange];
    if (showLog) [body scrollRectToVisible:logView.frame];
}
- (void)notice:(NSString *)message error:(BOOL)error {
    feedback.textColor = error ? NSColor.systemOrangeColor : NSColor.secondaryLabelColor;
    feedback.stringValue = message ?: @"";
    feedback.toolTip = message;
    [self arrange];
}
- (void)state:(NSString *)title color:(NSColor *)color {
    status.stringValue = title;
    status.toolTip = title;
    indicator.textColor = color;
}
- (NSArray *)fields {
    return @[displayName,server,account,password,secret,group,dns,domains,website];
}
- (void)setEditing:(BOOL)enabled {
    for (NSTextField *field in self.fields) field.enabled = enabled;
    remember.enabled = picker.enabled = save.enabled = add.enabled = enabled;
    remove.enabled = enabled;
}
- (NSDictionary *)form {
    NSCharacterSet *spaces = NSCharacterSet.whitespaceAndNewlineCharacterSet;
    NSString *(^trim)(NSTextField *) = ^NSString *(NSTextField *field) {
        return [field.stringValue stringByTrimmingCharactersInSet:spaces];
    };
    return @{@"id":profiles[selected][@"id"], @"name":trim(displayName),
             @"server":trim(server).lowercaseString, @"username":trim(account),
             @"group":trim(group), @"domains":trim(domains).lowercaseString,
             @"dns":trim(dns), @"website":trim(website), @"remember":@(remember.state == NSControlStateValueOn)};
}
- (void)persist {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    [defaults setObject:profiles forKey:@"VPNProfiles"];
    [defaults setObject:profiles[selected][@"id"] forKey:@"SelectedVPN"];
}
- (void)refreshPicker {
    [picker removeAllItems];
    for (NSDictionary *profile in profiles) {
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:profile[@"name"] action:nil keyEquivalent:@""];
        [picker.menu addItem:item];
    }
    [picker selectItemAtIndex:selected];
}
- (BOOL)keychainOK:(OSStatus)code {
    if (code == errSecSuccess) return YES;
    status.stringValue = [NSString stringWithFormat:L(@"Keychain error (%d)",@"钥匙串操作失败（%d）"), (int)code];
    NSString *message = CFBridgingRelease(SecCopyErrorMessageString(code, NULL));
    if (message) [self notice:message error:YES];
    return NO;
}
- (void)fillSecrets {
    loadedCredentials = NO;
    secret.placeholderString = L(@"Pre-shared key",@"预共享密钥");
    secret.stringValue = password.stringValue = @"";
    if (!remember.state) return;
    NSDictionary *values = nil;
    OSStatus code = readSecrets(profiles[selected], &values);
    if (code == errSecItemNotFound) {
        status.stringValue = L(@"Enter credentials again.",@"请重新填写凭据。");
    } else if ([self keychainOK:code]) {
        loadedCredentials = YES;
        secret.stringValue = values[@"IKE"];
        password.stringValue = values[@"XAUTH"];
    }
}
- (void)loadSelected {
    loading = YES;
    NSDictionary *profile = profiles[selected];
    [self refreshPicker];
    displayName.stringValue = profile[@"name"];
    server.stringValue = profile[@"server"];
    account.stringValue = profile[@"username"];
    group.stringValue = profile[@"group"];
    dns.stringValue = profile[@"dns"];
    domains.stringValue = profile[@"domains"];
    website.stringValue = profile[@"website"];
    remember.state = [profile[@"remember"] boolValue];
    [self state:L(@"Disconnected",@"未连接") color:NSColor.lightGrayColor];
    showSettings = !server.stringValue.length;
    showLog = NO;
    [self notice:@"" error:NO];
    [body scrollPoint:NSZeroPoint];
    details.string = @"";
    [self fillSecrets];
    dirty = loading = NO;
    [self arrange];
}
- (void)controlTextDidChange:(NSNotification *)note {
    if (loading) return;
    if ((note.object == password || note.object == secret) && !remember.state) return;
    if (!dirty) {
        dirty = YES;
        [self arrange];
    }
    if (note.object == server || note.object == account || note.object == group) {
        if (loadedCredentials && ![credentialScope(self.form) isEqual:credentialScope(profiles[selected])]) {
            loadedCredentials = NO;
            secret.stringValue = password.stringValue = @"";
            secret.placeholderString = L(@"Re-enter credentials",@"请重新输入凭据");
        }
    }
}
- (void)changedRemember:(id)sender { dirty = YES; [self arrange]; }
- (BOOL)validate:(NSDictionary *)candidate {
    NSString *problem = nil;
    NSString *hostPattern = @"(?i)(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\\.?";
    NSPredicate *validHost = [NSPredicate predicateWithFormat:@"SELF MATCHES %@",hostPattern];
    struct in_addr address;
    if (![candidate[@"name"] length] || ![candidate[@"username"] length])
        problem = L(@"Enter a display name and an account.",@"请填写显示名称和账号。");
    else if (![validHost evaluateWithObject:candidate[@"server"]] && inet_pton(AF_INET,[candidate[@"server"] UTF8String],&address) != 1)
        problem = L(@"Enter a server hostname or IPv4 address.",@"服务器请填域名或 IPv4 地址。");
    else if ([candidate[@"dns"] length] && inet_pton(AF_INET,[candidate[@"dns"] UTF8String],&address) != 1)
        problem = L(@"Enter a DNS IPv4 address or leave it blank.",@"DNS 请填 IPv4 地址或留空。");
    else if ([candidate[@"website"] length]) {
        NSURL *url = [NSURL URLWithString:candidate[@"website"]];
        if (![url.scheme.lowercaseString isEqualToString:@"https"] || !url.host.length || url.user || url.password)
            problem = L(@"Enter an HTTPS portal URL or leave it blank.",@"观测网站请填 HTTPS 网址或留空。");
    }
    if (!problem) {
        NSCharacterSet *separators = [NSCharacterSet characterSetWithCharactersInString:@" ,，;；\n\r\t"];
        NSMutableSet *zones = [NSMutableSet set];
        for (NSString *rule in [candidate[@"domains"] componentsSeparatedByCharactersInSet:separators]) {
            if (!rule.length) continue;
            NSString *zone = [rule hasPrefix:@"*."] ? [rule substringFromIndex:2] : rule;
            if (![validHost evaluateWithObject:zone]) {
                problem = L(@"Invalid domain. Use example.org or *.example.org.",@"域名格式应为 example.org 或 *.example.org。");
                break;
            }
            [zones addObject:zone];
        }
        if (!problem && (!zones.count || zones.count > 64))
            problem = L(@"Enter 1–64 routing domains.",@"请填写 1 至 64 个分流域名。");
    }
    if (problem) {
        showSettings = YES;
        [self notice:problem error:YES];
        [body scrollRectToVisible:advanced.frame];
    }
    return !problem;
}
- (BOOL)saveProfile {
    NSDictionary *candidate = self.form;
    if (![self validate:candidate]) return NO;
    if (remember.state) {
        if (!secret.stringValue.length || !password.stringValue.length) {
            status.stringValue = L(@"Enter both secrets to save them.",@"请填写密码与共享密钥后再保存。");
            return NO;
        }
        if (![self keychainOK:storeSecrets(candidate,secret.stringValue,password.stringValue)]) return NO;
    } else if ([profiles[selected][@"remember"] boolValue] && ![self keychainOK:forgetSecrets(candidate[@"id"])]) {
        return NO;
    }
    loadedCredentials = remember.state == NSControlStateValueOn;
    profiles[selected] = candidate;
    [self persist];
    [self refreshPicker];
    dirty = NO;
    [self notice:L(@"Profile saved",@"配置已保存") error:NO];
    return YES;
}
- (void)saveAction:(id)sender { [self saveProfile]; }
- (BOOL)canLeave {
    if (!dirty) return YES;
    NSAlert *alert = [NSAlert new];
    alert.messageText = L(@"Save changes to this VPN?",@"保存当前 VPN 的更改？");
    [alert addButtonWithTitle:L(@"Save",@"保存")];
    [alert addButtonWithTitle:L(@"Cancel",@"取消")];
    [alert addButtonWithTitle:L(@"Discard",@"放弃更改")];
    NSModalResponse result = [alert runModal];
    if (result == NSAlertFirstButtonReturn) return [self saveProfile];
    return result == NSAlertThirdButtonReturn;
}
- (void)selectProfile:(id)sender {
    NSInteger next = picker.indexOfSelectedItem;
    [picker selectItemAtIndex:selected];
    if (next < 0 || next == selected || ![self canLeave]) return;
    if (![profiles[selected][@"server"] length]) {
        [profiles removeObjectAtIndex:selected];
        if (next > selected) next--;
    }
    selected = next;
    [self loadSelected];
    [self persist];
}
- (NSDictionary *)blankProfile {
    return @{@"id":NSUUID.UUID.UUIDString, @"name":L(@"New VPN",@"新 VPN"), @"server":@"",
             @"username":@"", @"group":@"", @"dns":@"", @"domains":@"", @"website":@"", @"remember":@NO};
}
- (void)addProfile:(id)sender {
    if (![self canLeave]) return;
    if (![profiles[selected][@"server"] length]) [profiles removeObjectAtIndex:selected];
    [profiles addObject:self.blankProfile];
    selected = profiles.count - 1;
    [self loadSelected];
    [window makeFirstResponder:displayName];
    [displayName selectText:nil];
}
- (void)removeProfile:(id)sender {
    NSAlert *alert = [NSAlert new];
    alert.messageText = [NSString stringWithFormat:L(@"Remove “%@” and its saved credentials?",@"删除“%@”及保存的凭据？"), profiles[selected][@"name"]];
    [alert addButtonWithTitle:L(@"Cancel",@"取消")];
    [alert addButtonWithTitle:L(@"Remove",@"删除")];
    if ([alert runModal] != NSAlertSecondButtonReturn) return;
    if ([profiles[selected][@"remember"] boolValue] && ![self keychainOK:forgetSecrets(profiles[selected][@"id"])]) return;
    [profiles removeObjectAtIndex:selected];
    if (!profiles.count) [profiles addObject:self.blankProfile];
    selected = MIN(selected,(NSInteger)profiles.count-1);
    [self loadSelected];
    [self persist];
}
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    signal(SIGPIPE, SIG_IGN);
    NSMenu *bar = [NSMenu new];
    NSMenuItem *appMenu = [bar addItemWithTitle:@"" action:nil keyEquivalent:@""];
    appMenu.submenu = [NSMenu new];
    [appMenu.submenu addItemWithTitle:L(@"About THU Observer",@"关于 THU Observer") action:@selector(orderFrontStandardAboutPanel:) keyEquivalent:@""];
    [appMenu.submenu addItemWithTitle:L(@"Quit THU Observer",@"退出 THU Observer") action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenuItem *edit = [bar addItemWithTitle:L(@"Edit",@"编辑") action:nil keyEquivalent:@""];
    edit.submenu = [[NSMenu alloc] initWithTitle:edit.title];
    for (NSArray *item in @[@[L(@"Cut",@"剪切"),@"cut:",@"x"], @[L(@"Copy",@"复制"),@"copy:",@"c"], @[L(@"Paste",@"粘贴"),@"paste:",@"v"], @[L(@"Select All",@"全选"),@"selectAll:",@"a"]])
        [edit.submenu addItemWithTitle:item[0] action:NSSelectorFromString(item[1]) keyEquivalent:item[2]];
    NSApp.mainMenu = bar;
    window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,504,492)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable|NSWindowStyleMaskFullSizeContentView
        backing:NSBackingStoreBuffered defer:NO];
    window.title = @"THU Observer";
    window.titleVisibility = NSWindowTitleHidden;
    window.titlebarAppearsTransparent = YES;
    window.movableByWindowBackground = YES;
    window.delegate = self;
    window.releasedWhenClosed = NO;
    window.contentView = [[FlippedView alloc] initWithFrame:window.contentView.bounds];
    ObservatorySky *sky = [[ObservatorySky alloc] initWithFrame:NSMakeRect(0,0,504,126)];
    [window.contentView addSubview:sky];
    [self label:@"THU Observer" in:sky frame:NSMakeRect(26,54,300,36) size:26 bold:YES].textColor = NSColor.whiteColor;
    indicator = [self label:@"●" in:sky frame:NSMakeRect(27,30,16,20) size:12 bold:NO];
    indicator.textColor = NSColor.lightGrayColor;
    status = [self label:@"" in:sky frame:NSMakeRect(45,29,305,22) size:13 bold:NO];
    status.textColor = NSColor.whiteColor;
    status.lineBreakMode = NSLineBreakByTruncatingTail;
    viewport = [[NSScrollView alloc] initWithFrame:NSZeroRect];
    viewport.drawsBackground = NO;
    viewport.automaticallyAdjustsContentInsets = NO;
    viewport.hasVerticalScroller = YES;
    viewport.scrollerStyle = NSScrollerStyleOverlay;
    viewport.autohidesScrollers = YES;
    body = [[FlippedView alloc] initWithFrame:NSMakeRect(0,0,504,320)];
    viewport.documentView = body;
    [window.contentView addSubview:viewport];

    Panel *selection = [self panelAt:18 height:46 dividers:@[]];
    NSImageView *network = [[NSImageView alloc] initWithFrame:NSMakeRect(16,12,22,22)];
    network.image = [NSImage imageWithSystemSymbolName:@"network" accessibilityDescription:nil];
    network.contentTintColor = NSColor.systemPurpleColor;
    [selection addSubview:network];
    picker = [[NSPopUpButton alloc] initWithFrame:NSMakeRect(45,8,352,30) pullsDown:NO];
    picker.bordered = NO;
    picker.font = [NSFont systemFontOfSize:15 weight:NSFontWeightSemibold];
    picker.target = self;
    picker.action = @selector(selectProfile:);
    [picker setAccessibilityLabel:L(@"VPN configurations",@"VPN 配置")];
    [selection addSubview:picker];
    add = [NSButton buttonWithImage:[NSImage imageWithSystemSymbolName:@"plus.circle" accessibilityDescription:L(@"Add VPN",@"添加 VPN")]
                              target:self action:@selector(addProfile:)];
    add.frame = NSMakeRect(409,10,28,26);
    add.imageScaling = NSImageScaleProportionallyUpOrDown;
    add.contentTintColor = NSColor.systemPurpleColor;
    add.bordered = NO;
    add.toolTip = L(@"Add VPN",@"添加 VPN");
    [selection addSubview:add];

    Panel *credentials = [self panelAt:76 height:126 dividers:@[@42,@84]];
    account = [self field:L(@"Account",@"账号") in:credentials row:0 masked:NO];
    password = [self field:L(@"Password",@"密码") in:credentials row:1 masked:YES];
    secret = [self field:L(@"Shared secret",@"共享密钥") in:credentials row:2 masked:YES];
    password.placeholderString = L(@"Observer password",@"观测密码");
    remember = [NSButton checkboxWithTitle:L(@"Save password and shared secret in Keychain",@"在钥匙串中保存密码与共享密钥") target:self action:@selector(changedRemember:)];
    remember.frame = NSMakeRect(29,213,448,24);
    [body addSubview:remember];
    advancedButton = [self disclosure:L(@"VPN settings",@"VPN 设置") action:@selector(toggleSettings:)];
    advanced = [self panelAt:282 height:252 dividers:@[@42,@84,@126,@168,@210]];
    displayName = [self field:L(@"Display name",@"显示名称") in:advanced row:0 masked:NO];
    server = [self field:L(@"Server",@"服务器地址") in:advanced row:1 masked:NO];
    server.placeholderString = @"vpn.example.org";
    group = [self field:L(@"Group name",@"组名") in:advanced row:2 masked:NO];
    group.placeholderString = L(@"Optional IKE group ID",@"可选的 IKE 组标识");
    domains = [self field:L(@"VPN domains",@"分流域名") in:advanced row:3 masked:NO];
    domains.placeholderString = @"*.example.org, example.edu";
    domains.toolTip = L(@"Use commas. Each domain includes all its subdomains.",@"用逗号分隔，每个域名包含所有子域名。");
    dns = [self field:L(@"VPN DNS",@"内网 DNS") in:advanced row:4 masked:NO];
    dns.placeholderString = L(@"Automatic or IPv4",@"自动获取，或填写 IPv4");
    website = [self field:L(@"Portal URL",@"观测网站") in:advanced row:5 masked:NO];
    website.placeholderString = L(@"Optional HTTPS URL",@"可选的 HTTPS 网址");
    remove = [NSButton buttonWithTitle:L(@"Remove VPN…",@"删除 VPN…") target:self action:@selector(removeProfile:)];
    remove.bordered = NO;
    remove.contentTintColor = NSColor.systemRedColor;
    [body addSubview:remove];
    protocolLabel = [self label:@"Cisco IPSec  ·  IKEv1  ·  UDP 4500" in:body frame:NSZeroRect size:12 bold:NO];
    protocolLabel.textColor = NSColor.secondaryLabelColor;
    logButton = [self disclosure:L(@"Connection log",@"连接日志") action:@selector(toggleLog:)];
    logView = [[NSScrollView alloc] initWithFrame:NSMakeRect(24,0,456,132)];
    logView.hasVerticalScroller = YES;
    logView.borderType = NSBezelBorder;
    details = [[NSTextView alloc] initWithFrame:logView.contentView.bounds];
    details.editable = NO;
    details.autoresizingMask = NSViewWidthSizable;
    details.font = [NSFont monospacedSystemFontOfSize:11 weight:NSFontWeightRegular];
    details.textContainerInset = NSMakeSize(8,6);
    logView.documentView = details;
    [body addSubview:logView];
    feedback = [NSTextField wrappingLabelWithString:@""];
    feedback.font = [NSFont systemFontOfSize:12];
    feedback.selectable = YES;
    footer = [[FlippedView alloc] initWithFrame:NSMakeRect(0,0,504,72)];
    [window.contentView addSubview:footer];
    [footer addSubview:feedback];
    NSBox *rule = [[NSBox alloc] initWithFrame:NSMakeRect(0,0,504,1)];
    rule.boxType = NSBoxSeparator;
    [footer addSubview:rule];
    portal = [self button:L(@"Open portal",@"打开观测网站") x:21 width:135 action:@selector(openPortal:)];
    portal.enabled = NO;
    portal.hidden = YES;
    save = [self button:L(@"Save",@"保存") x:210 width:100 action:@selector(saveAction:)];
    recheck = [self button:L(@"Check again",@"重新检测") x:162 width:138 action:@selector(checkPortal:)];
    recheck.hidden = YES;
    connect = [[ConnectButton alloc] initWithFrame:NSMakeRect(318,16,162,40)];
    connect.title = L(@"Connect",@"连接");
    connect.keyEquivalent = @"\r";
    connect.target = self;
    connect.action = @selector(toggle:);
    connect.bordered = NO;
    [footer addSubview:connect];
    [self arrange];
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    profiles = [[defaults arrayForKey:@"VPNProfiles"] mutableCopy];
    if (!profiles.count) {
        NSDictionary *lco = @{@"id":NSUUID.UUID.UUIDString, @"name":@"LCO", @"server":@"vpn.lco.cl",
            @"username":@"baade.observer", @"group":@"", @"domains":@"*.lco.cl", @"dns":@"10.8.8.11",
            @"website":@"https://observer.lco.cl/", @"remember":@NO};
        profiles = [NSMutableArray arrayWithObject:lco];
    }
    for (NSUInteger i=0; i<profiles.count; i++) {
        if ([profiles[i][@"id"] isEqual:[defaults stringForKey:@"SelectedVPN"]]) selected = i;
    }
    [self loadSelected];
    [window center];
    [window makeKeyAndOrderFront:nil];
    [window makeFirstResponder:loadedCredentials ? (NSResponder *)connect : password];
    [NSApp activateIgnoringOtherApps:YES];
}
- (void)log:(NSString *)line {
    [details.textStorage appendAttributedString:[[NSAttributedString alloc] initWithString:[line stringByAppendingString:@"\n"]
        attributes:@{NSFontAttributeName:details.font, NSForegroundColorAttributeName:NSColor.labelColor}]];
    [details scrollRangeToVisible:NSMakeRange(details.string.length,0)];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
        willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
        completionHandler:(void (^)(NSURLRequest *))completionHandler {
    // The configured portal often redirects to a sign-in service.
    completionHandler(nil);
}
- (void)cancelCheck {
    [portalSession invalidateAndCancel];
    portalSession = nil;
    recheck.enabled = YES;
}
- (void)checkPortal:(id)sender {
    if (!portal.enabled || stopping) return;
    [self cancelCheck];
    NSURL *url = [NSURL URLWithString:profiles[selected][@"website"]];
    NSString *host = url.host.lowercaseString;
    BOOL matches = NO;
    NSCharacterSet *separators = [NSCharacterSet characterSetWithCharactersInString:@" ,，;；\n\r\t"];
    for (NSString *rule in [profiles[selected][@"domains"] componentsSeparatedByCharactersInSet:separators]) {
        if (!rule.length) continue;
        NSString *zone = [rule hasPrefix:@"*."] ? [rule substringFromIndex:2] : rule;
        if ([zone hasSuffix:@"."]) zone = [zone substringToIndex:zone.length-1];
        if ([host isEqual:zone] || [host hasSuffix:[@"." stringByAppendingString:zone]]) matches = YES;
    }
    if (!matches) {
        [self notice:L(@"The portal is outside this VPN’s routing domains. Check VPN settings.",
                       @"观测网站不在分流域名中，请检查 VPN 设置。") error:YES];
        return;
    }
    [self notice:L(@"Checking the portal…",@"正在检测观测网站…") error:NO];
    recheck.enabled = NO;
    NSURLSessionConfiguration *configuration = NSURLSessionConfiguration.ephemeralSessionConfiguration;
    configuration.URLCredentialStorage = nil;
    configuration.HTTPCookieStorage = nil;
    configuration.timeoutIntervalForResource = 12;
    configuration.timeoutIntervalForRequest = 10;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:configuration delegate:self
                                                    delegateQueue:NSOperationQueue.mainQueue];
    portalSession = session;
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    request.HTTPMethod = @"HEAD";
    [[session dataTaskWithRequest:request completionHandler:^(__unused NSData *data, NSURLResponse *response, NSError *error) {
        if (self->portalSession != session) return;
        NSInteger code = [(NSHTTPURLResponse *)response statusCode];
        NSString *result = error ? error.localizedDescription : [NSString stringWithFormat:@"HTTP %ld",(long)code];
        [self log:[L(@"Portal · ",@"观测网站 · ") stringByAppendingString:result]];
        if (!error && code >= 200 && code < 400) {
            [self notice:L(@"Portal reachable",@"观测网站可访问") error:NO];
            [self cancelCheck];
            return;
        }
        if (!error && (code == 401 || code == 403 || code == 405)) {
            [self notice:[NSString stringWithFormat:L(@"Portal responded (%@). Open it to check access.",
                                                     @"观测网站已响应（%@），请打开网站确认访问权限。"),result] error:NO];
            [self cancelCheck];
            return;
        }
        // Compare with direct IPv4 in the user's session, never in the privileged worker.
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
            if (portalUsesFakeIP(host)) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (self->portalSession != session) return;
                    [self cancelCheck];
                    [self log:[NSString stringWithFormat:@"TUN: %@ → Fake-IP (198.18.0.0/15)",host]];
                    [self notice:L(@"The portal still resolves to a TUN Fake-IP. Exclude its domain from Fake-IP in Clash and check again.",
                                   @"观测网站仍解析到 TUN 虚拟地址。请在 Clash 的 Fake-IP 过滤中排除观测域名，再点重新检测。") error:YES];
                });
                return;
            }
            NSTask *probe = [NSTask new];
            probe.executableURL = [NSURL fileURLWithPath:@"/usr/bin/curl"];
            probe.arguments = @[@"-q",@"-4",@"--noproxy",@"*",@"--silent",@"--head",@"--max-time",@"10",
                                @"--output",@"/dev/null",@"--write-out",@"%{http_code}",@"--",url.absoluteString];
            NSPipe *output = [NSPipe pipe];
            probe.standardOutput = output;
            probe.standardError = NSFileHandle.fileHandleWithNullDevice;
            int exitCode = -1;
            NSInteger direct = 0;
            if ([probe launchAndReturnError:nil]) {
                [probe waitUntilExit];
                exitCode = probe.terminationStatus;
                NSData *bytes = output.fileHandleForReading.readDataToEndOfFile;
                direct = [[NSString alloc] initWithData:bytes encoding:NSUTF8StringEncoding].integerValue;
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self->portalSession != session) return;
                [self cancelCheck];
                [self log:[NSString stringWithFormat:@"IPv4 · curl %d · HTTP %ld",exitCode,(long)direct]];
                NSString *hint;
                if (!exitCode && direct >= 200 && direct < 400) {
                    hint = L(@"Direct IPv4 works. Check the browser’s proxy exceptions and secure DNS.",
                             @"IPv4 直连可用，请检查浏览器的代理例外和安全 DNS。");
                } else if (exitCode == 6) {
                    hint = L(@"The portal name could not be resolved. Check VPN DNS and routing domains.",
                             @"观测网站解析失败，请检查内网 DNS 和分流域名。");
                } else if (exitCode == 60) {
                    hint = L(@"The portal certificate could not be verified. Check the URL and Mac clock.",
                             @"网站证书验证失败，请检查观测网址与系统时间。");
                } else if (direct >= 400) {
                    hint = [NSString stringWithFormat:L(@"The portal returned HTTP %ld. Check the URL or site status.",
                                                       @"网站返回 HTTP %ld，请检查网址或网站服务状态。"),(long)direct];
                } else {
                    hint = L(@"VPN connected, but the portal did not respond. Check its address and other VPN routes.",
                             @"VPN 已连接，观测网站未响应。请检查网址和其他 VPN 的路由。");
                }
                [self notice:hint error:YES];
            });
        });
    }] resume];
}
- (NSString *)failureHint {
    NSString *log = details.string.lowercaseString;
    if ([log containsString:@"无法解析 vpn 服务器"])
        return L(@"Cannot resolve the VPN gateway. Check the server name and network DNS.",@"无法解析 VPN 网关，请检查服务器名称和当前网络 DNS。");
    if ([log containsString:@"代理的虚拟地址"])
        return L(@"Exclude the gateway from Clash Fake-IP or enter its real IPv4 address.",
                 @"请在 Clash 的 Fake-IP 过滤中排除网关域名，或填写网关的真实 IPv4 地址。");
    if ([lastFailure hasPrefix:@"TUN:"])
        return L(@"Check the gateway /32 in Clash TUN route exclusions. See the connection log for the address.",
                 @"请在 Clash 的 TUN 路由排除中添加网关的 /32 地址，具体地址见连接日志。");
    if ([log containsString:@"xauth authentication failed"] || [log containsString:@"(myself) failed"])
        return L(@"Authentication failed. Check the account and password.",@"认证失败，请检查账号和观测密码。");
    if ([log containsString:@"no proposal chosen"] || [log containsString:@"no_prop"])
        return L(@"Gateway and VPN settings did not agree on an IPsec proposal.",@"网关未接受当前 IPsec 加密参数。");
    if ([log containsString:@"address already in use"] || [log containsString:@"nat-t socket"])
        return L(@"UDP 4500 is busy. Disconnect other IPsec sessions and retry.",@"UDP 4500 已被占用，请断开其他 IPsec 会话后重试。");
    if ([log containsString:@"giving up after"] || [log containsString:@"not established after"]) {
        if ([log containsString:@"id hash"] && ![log containsString:@"xauth authentication"])
            return L(@"The gateway stopped responding during authentication. Check the shared secret and group.",
                     @"网关在认证阶段停止响应，请检查共享密钥和组名。");
        return L(@"The gateway timed out. Check the server address and UDP 4500 connectivity.",
                 @"网关响应超时，请检查服务器地址和 UDP 4500 连通性。");
    }
    return lastFailure.length ? lastFailure : L(@"The VPN worker exited. Check the connection log or reinstall the package.",
                                               @"VPN 服务已退出，请检查连接日志或重新安装完整安装包。");
}
- (void)openPortal:(id)sender {
    [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:profiles[selected][@"website"]]];
}
- (void)closeWorker {
    if (worker) fclose(worker);
    worker = NULL;
    workerFD = -1;
}
- (BOOL)ensureWorker {
    if (worker) {
        struct pollfd pfd = {fileno(worker), POLLIN, 0};
        // No unsolicited data is expected between sessions. A stale pipe must
        // never receive credentials after a worker exit or package upgrade.
        if (poll(&pfd, 1, 0) == 0) return YES;
        [self closeWorker];
    }
    AuthorizationRef authorization = NULL;
    FILE *pipe = NULL;
    char *args[] = {NULL};
    OSStatus result = AuthorizationCreate(NULL,kAuthorizationEmptyEnvironment,kAuthorizationFlagDefaults,&authorization);
    if (result == errAuthorizationSuccess) {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        result = AuthorizationExecuteWithPrivileges(authorization,engine.fileSystemRepresentation,0,args,&pipe);
#pragma clang diagnostic pop
        AuthorizationFree(authorization,kAuthorizationFlagDefaults);
    }
    if (result != errAuthorizationSuccess || !pipe) {
        status.stringValue = result == errAuthorizationCanceled ? L(@"Authorization canceled",@"已取消授权") :
            [NSString stringWithFormat:L(@"Authorization failed (%d)",@"系统授权失败（%d）"),(int)result];
        return NO;
    }
    if (fcntl(fileno(pipe), F_SETFD, FD_CLOEXEC) == -1) {
        fclose(pipe);
        status.stringValue = L(@"Could not initialize the VPN worker.",@"无法初始化 VPN 服务。");
        return NO;
    }
    setvbuf(pipe,NULL,_IONBF,0);
    worker = pipe;
    workerFD = fileno(pipe);
    return YES;
}
- (BOOL)sendWorkerData:(NSData *)data {
    const uint8_t *bytes = data.bytes;
    size_t remaining = data.length;
    while (remaining) {
        ssize_t sent = write(workerFD,bytes,remaining);
        if (sent < 0 && errno == EINTR) continue;
        if (sent <= 0) return NO;
        bytes += sent;
        remaining -= sent;
    }
    return YES;
}
- (void)stopSession {
    if (stopping) return;
    stopping = YES;
    connect.enabled = NO;
    portal.enabled = NO;
    [self cancelCheck];
    [self state:L(@"Disconnecting…",@"正在断开…") color:NSColor.systemYellowColor];
    [self notice:@"" error:NO];
    if (worker && ![self sendWorkerData:[@"stop\n" dataUsingEncoding:NSUTF8StringEncoding]]) {
        shutdown(workerFD, SHUT_RDWR);
    }
}
- (void)toggle:(id)sender {
    if (busy) { [self stopSession]; return; }
    if (!account.stringValue.length || !secret.stringValue.length || !password.stringValue.length) {
        [self notice:L(@"Enter your account, password and shared secret.",@"请填写账号、密码和共享密钥。") error:YES];
        return;
    }
    if (![self saveProfile]) return;
    [self notice:@"" error:NO];
    if (![[NSFileManager defaultManager] isExecutableFileAtPath:engine]) {
        status.stringValue = L(@"Install the THU Observer package first.",@"请先用安装包安装 THU Observer。");
        return;
    }
    NSMutableDictionary *request = [profiles[selected] mutableCopy];
    request[@"IKE"] = secret.stringValue;
    request[@"XAUTH"] = password.stringValue;
    NSMutableData *json = [[NSJSONSerialization dataWithJSONObject:request options:0 error:nil] mutableCopy];
    [json appendBytes:"\n" length:1];
    if (!json || json.length > 8192) {
        [self notice:L(@"Invalid or oversized VPN profile.",@"VPN 配置无效或过长。") error:YES];
        return;
    }
    if (![self ensureWorker]) return;
    FILE *pipe = worker;
    if (![self sendWorkerData:json]) {
        [self closeWorker];
        status.stringValue = L(@"Could not send credentials to the VPN engine.",@"无法将凭据传给 VPN 引擎。");
        return;
    }
    lastFailure = nil;
    busy = YES;
    stopping = NO;
    [self setEditing:NO];
    secret.stringValue = password.stringValue = @"";
    details.string = @"";
    connect.title = L(@"Disconnect",@"断开");
    showSettings = showLog = NO;
    [self state:L(@"Connecting…",@"正在连接…") color:NSColor.systemYellowColor];
    [self notice:@"" error:NO];
    [body scrollPoint:NSZeroPoint];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        char *buffer = NULL;
        size_t size = 0;
        BOOL clean = NO, idle = NO;
        while (getline(&buffer,&size,pipe) >= 0) {
            @autoreleasepool {
                NSString *line = [@(buffer) stringByTrimmingCharactersInSet:NSCharacterSet.newlineCharacterSet];
                if ([line isEqualToString:@"@LCO_STOPPED@"]) { clean = idle = YES; break; }
                if ([line isEqualToString:@"@LCO_FAILED@"]) { idle = YES; break; }
                dispatch_async(dispatch_get_main_queue(), ^{
                    if ([line isEqualToString:@"@LCO_READY@"]) {
                        if (!self->stopping) {
                            [self state:[L(@"Connected · ",@"已连接 · ") stringByAppendingString:self->profiles[self->selected][@"name"]]
                                   color:NSColor.systemMintColor];
                            self->portal.enabled = [self->profiles[self->selected][@"website"] length] > 0;
                            [self arrange];
                            if (self->portal.enabled) [self checkPortal:nil];
                        }
                    } else {
                        if ([line hasPrefix:@"@LCO_ERROR@ "]) {
                            self->lastFailure = [line substringFromIndex:[@"@LCO_ERROR@ " length]];
                            [self log:self->lastFailure];
                        } else {
                            [self log:line];
                        }
                    }
                });
            }
        }
        free(buffer);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!idle || self->quitting) [self closeWorker];
            self->busy = self->stopping = NO;
            [self setEditing:YES];
            self->connect.enabled = YES;
            self->portal.enabled = NO;
            self->connect.title = L(@"Connect",@"连接");
            [self cancelCheck];
            [self state:clean ? L(@"Disconnected",@"未连接") : L(@"Connection ended",@"连接已结束")
                   color:clean ? NSColor.lightGrayColor : NSColor.systemOrangeColor];
            self->showLog = !clean;
            [self notice:clean ? @"" : [self failureHint] error:!clean];
            if (!clean) [self->body scrollRectToVisible:self->logView.frame];
            if (!self->quitting) [self fillSecrets];
            if (self->quitting) [NSApp replyToApplicationShouldTerminate:YES];
        });
    });
}
- (BOOL)windowShouldClose:(NSWindow *)sender { [NSApp terminate:nil]; return NO; }
- (void)applicationWillTerminate:(NSNotification *)note { [self closeWorker]; }
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (!busy) return [self canLeave] ? NSTerminateNow : NSTerminateCancel;
    quitting = YES;
    [self stopSession];
    return NSTerminateLater;
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) Observer *delegate = [Observer new];
        app.delegate = delegate;
        [app run];
        (void)delegate;
    }
    return 0;
}

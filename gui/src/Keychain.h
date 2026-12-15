#import <Foundation/Foundation.h>
#import <Security/Security.h>

// Store both secrets in one item, bound to the profile and authentication endpoint.
static NSDictionary *itemQuery(NSString *identifier) {
    return @{(id)kSecClass:(id)kSecClassGenericPassword,
             (id)kSecAttrService:@"org.thu-observer.client.vpn",
             (id)kSecAttrAccount:identifier};
}

static NSArray *credentialScope(NSDictionary *profile) {
    return @[profile[@"server"], profile[@"username"], profile[@"group"]];
}

static OSStatus readSecrets(NSDictionary *profile, NSDictionary **result) {
    NSMutableDictionary *query = [itemQuery(profile[@"id"]) mutableCopy];
    query[(id)kSecReturnData] = @YES;
    CFTypeRef data = NULL;
    OSStatus code = SecItemCopyMatching((__bridge CFDictionaryRef)query, &data);
    if (code != errSecSuccess) return code;
    NSDictionary *values = [NSJSONSerialization JSONObjectWithData:CFBridgingRelease(data) options:0 error:nil];
    if (![values isKindOfClass:NSDictionary.class] ||
        ![values[@"scope"] isEqual:credentialScope(profile)] ||
        ![values[@"IKE"] isKindOfClass:NSString.class] ||
        ![values[@"XAUTH"] isKindOfClass:NSString.class]) return errSecDecode;
    *result = values;
    return errSecSuccess;
}

static OSStatus forgetSecrets(NSString *identifier) {
    OSStatus code = SecItemDelete((__bridge CFDictionaryRef)itemQuery(identifier));
    return code == errSecItemNotFound ? errSecSuccess : code;
}

static OSStatus storeSecrets(NSDictionary *profile, NSString *secret, NSString *password) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:@{@"scope":credentialScope(profile),
                    @"IKE":secret, @"XAUTH":password} options:0 error:nil];
    if (!data) return errSecParam;
    NSDictionary *values = @{(id)kSecValueData:data, (id)kSecAttrLabel:
                             [@"THU Observer · " stringByAppendingString:profile[@"name"]]};
    NSDictionary *query = itemQuery(profile[@"id"]);
    OSStatus code = SecItemUpdate((__bridge CFDictionaryRef)query, (__bridge CFDictionaryRef)values);
    if (code != errSecItemNotFound) return code;
    NSMutableDictionary *item = [query mutableCopy];
    [item addEntriesFromDictionary:values];
    return SecItemAdd((__bridge CFDictionaryRef)item, NULL);
}

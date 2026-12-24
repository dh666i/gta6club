using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Web.WebView2.Core;

namespace GTA6Club {
    internal static class PackedInterface {
        private const string Origin = "https://gta6club.local";
        private static readonly Dictionary<string,string> StaticFiles = new Dictionary<string,string> {
            {"/index.html","text/html; charset=utf-8"}, {"/assets/icons.css","text/css; charset=utf-8"},
            {"/assets/brand.png","image/png"}, {"/assets/club-coast.webp","image/webp"},
            {"/assets/vi-beach.jpg","image/jpeg"},
            {"/assets/vi-rooftop.jpg","image/jpeg"}, {"/assets/vi-sunset.jpg","image/jpeg"},
            {"/assets/vi-dusk.jpg","image/jpeg"}, {"/assets/vi-dock.jpg","image/jpeg"},
            {"/assets/vi-neon.jpg","image/jpeg"}, {"/assets/vi-bay.jpg","image/jpeg"},
            {"/assets/vi-mural.jpg","image/jpeg"},
            {"/assets/support-wechat.png","image/png"}, {"/assets/support-alipay.png","image/png"},
            {"/assets/icons.woff2","font/woff2"}, {"/assets/geist.woff2","font/woff2"}
        };

        private static Dictionary<string,byte[]> OpenScripts() {
            byte[] keys = Convert.FromBase64String(InterfaceKey.Keys), data;
            using (var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream(InterfaceKey.Name))
            using (var copy = new MemoryStream()) {
                if (resource == null) throw new InvalidDataException("启动器缺少内置界面。");
                resource.CopyTo(copy);
                data = copy.ToArray();
            }
            if (data.Length < 64) throw new InvalidDataException("内置界面不完整。");
            int end = data.Length - 32;
            byte[] auth = new byte[32], key = new byte[32], iv = new byte[16];
            Buffer.BlockCopy(keys, 32, auth, 0, 32);
            Buffer.BlockCopy(keys, 0, key, 0, 32);
            Buffer.BlockCopy(data, 0, iv, 0, 16);
            using (var mac = new HMACSHA256(auth)) {
                byte[] tag = mac.ComputeHash(data, 0, end);
                int difference = 0;
                for (int i=0; i<tag.Length; i++) difference |= tag[i] ^ data[end+i];
                if (difference != 0) throw new InvalidDataException("启动器界面校验失败，请重新取得完整程序。");
            }
            var result = new Dictionary<string,byte[]>(StringComparer.Ordinal);
            using (var aes = Aes.Create())
            using (var decrypt = aes.CreateDecryptor(key,iv))
            using (var plain = new MemoryStream(decrypt.TransformFinalBlock(data,16,end-16),false))
            using (var zip = new ZipArchive(plain,ZipArchiveMode.Read)) {
                foreach (var entry in zip.Entries) {
                    using (var input = entry.Open())
                    using (var output = new MemoryStream()) {
                        input.CopyTo(output);
                        result.Add("/"+entry.FullName, output.ToArray());
                    }
                }
            }
            return result;
        }

        internal static void Serve(CoreWebView2 core, string folder) {
            var scripts = OpenScripts();
            core.AddWebResourceRequestedFilter(Origin+"/*",CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += (sender,e) => {
                var uri = new Uri(e.Request.Uri);
                if (uri.GetLeftPart(UriPartial.Authority) != Origin) return;
                string path = uri.AbsolutePath, mime;
                byte[] content;
                if (scripts.TryGetValue(path,out content))
                    mime = path.EndsWith(".js",StringComparison.Ordinal) ? "text/javascript; charset=utf-8" : "text/css; charset=utf-8";
                else if (StaticFiles.TryGetValue(path,out mime))
                    content = File.ReadAllBytes(Path.Combine(folder,path.Substring(1).Replace('/','\\')));
                else {
                    e.Response = core.Environment.CreateWebResourceResponse(null,404,"Not Found","");
                    return;
                }
                e.Response = core.Environment.CreateWebResourceResponse(new MemoryStream(content,false),200,"OK",
                    "Content-Type: "+mime+"\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff");
            };
        }
    }
}

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("GTA 6 Club")]
[assembly: AssemblyProduct("GTA 6 Club")]
[assembly: AssemblyCompany("迟迟")]
[assembly: AssemblyCopyright("Copyright © 迟迟")]
[assembly: AssemblyDescription("GTA 6 Club")]
[assembly: AssemblyFileVersion(ClubPackage.Release.WindowsVersion)]
[assembly: AssemblyVersion(ClubPackage.Release.WindowsVersion)]

namespace ClubPackage {
    internal static class Entry {
        private const string Product = "GTA 6 Club";
        private const string Shell = "GTA 6 Club.exe";
        private const string IndexName = "club-files.tsv";
        private const string Magic = "GTA6CLUB.SINGLE1";
        private const int FooterBytes = 56;
        private const long MaxFile = 256L * 1024 * 1024;
        private const long MaxPayload = 512L * 1024 * 1024;
        private const long MaxUnpacked = 576L * 1024 * 1024;
        private static readonly StringComparer WindowsName = StringComparer.OrdinalIgnoreCase;

        private sealed class Record {
            public long Size;
            public string Hash;
            public ZipArchiveEntry Zip;
        }
        private sealed class FileSet {
            public readonly Dictionary<string, Record> Files = new Dictionary<string, Record>(WindowsName);
            public readonly HashSet<string> Directories = new HashSet<string>(WindowsName);
        }

        private static string Hex(byte[] bytes) {
            return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
        }

        // Opens exactly the embedded ZIP in the image. The source stream is owned by Main.
        private sealed class Slice : Stream {
            private readonly Stream file;
            private readonly long start;
            private readonly long count;
            private long pos;
            public Slice(Stream source, long offset, long length) {
                file = source; start = offset; count = length;
            }
            public override long Length { get { return count; } }
            public override long Position { get { return pos; } set { Seek(value, SeekOrigin.Begin); } }
            public override bool CanSeek { get { return true; } }
            public override bool CanRead { get { return true; } }
            public override bool CanWrite { get { return false; } }
            public override int Read(byte[] bytes, int at, int n) {
                file.Position = start + pos;
                int r = file.Read(bytes, at, (int)Math.Min(n, Math.Max(0L, count - pos)));
                pos += r;
                return r;
            }
            public override long Seek(long offset, SeekOrigin origin) {
                long value = (origin == SeekOrigin.Begin ? 0 : origin == SeekOrigin.Current ? pos : count) + offset;
                if (value < 0) throw Bad("程序包的文件位置无效。");
                pos = value;
                return pos;
            }
            public override void Flush() {}
            public override void SetLength(long value) { throw new NotSupportedException(); }
            public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
        }

        private static InvalidDataException Bad(string message) { return new InvalidDataException(message); }

        private static long CertificateOffset(BinaryReader reader) {
            Stream file = reader.BaseStream;
            if (file.Length < 64) return -1;
            file.Position = 60;
            long pe = reader.ReadUInt32();
            if (pe < 64 || pe > file.Length - 24) return -1;
            file.Position = pe;
            if (reader.ReadUInt32() != 0x4550) return -1;
            file.Position = pe + 20;
            int optionalSize = reader.ReadUInt16();
            long optional = pe + 24;
            file.Position = optional;
            int magic = reader.ReadUInt16();
            int first = magic == 0x20b ? 112 : magic == 0x10b ? 96 : 0;
            if (first == 0 || optionalSize < first + 40 || optional + optionalSize > file.Length) return -1;
            file.Position = optional + first - 4;
            if (reader.ReadUInt32() < 5) return -1;
            file.Position = optional + first + 32;
            long where = reader.ReadUInt32(), size = reader.ReadUInt32();
            return size >= 8 && where >= optional + optionalSize && where + size == file.Length ? where : -1;
        }

        private static Slice ReadFooter(Stream file, BinaryReader reader, long end, int paddingMax) {
            for (int pad = 0; pad <= paddingMax; pad++) {
                long footer = end - pad - FooterBytes;
                if (footer < 1) break;
                file.Position = footer;
                if (Encoding.ASCII.GetString(reader.ReadBytes(16)) != Magic) continue;
                long count = reader.ReadInt64();
                byte[] digest = reader.ReadBytes(32);
                if (count <= 0 || count > MaxPayload || count >= footer || Hex(digest) != Release.PayloadHash) continue;
                bool padding = true;
                for (int i = 0; i < pad; i++) padding &= reader.ReadByte() == 0;
                if (padding) return new Slice(file, footer - count, count);
            }
            return null;
        }

        private static Slice OpenPayload(Stream file) {
            using (var reader = new BinaryReader(file, Encoding.ASCII, true)) {
                var zip = ReadFooter(file, reader, file.Length, 0);
                if (zip == null) {
                    long signature = CertificateOffset(reader);
                    if (signature > 0) zip = ReadFooter(file, reader, signature, 7);
                }
                if (zip == null) throw Bad("文件不完整或已被更改。请重新取得完整的 GTA 6 Club.exe。");
                using (var hash = SHA256.Create())
                    if (Hex(hash.ComputeHash(zip)) != Release.PayloadHash)
                        throw Bad("内置文件校验失败。请重新取得完整的 GTA 6 Club.exe。");
                zip.Position = 0;
                return zip;
            }
        }

        private static bool DigestText(string s) {
            if (s == null || s.Length != 64) return false;
            foreach (char c in s) if (!(c >= '0' && c <= '9' || c >= 'a' && c <= 'f')) return false;
            return true;
        }

        private static bool FlatName(string name) {
            if (name.Length == 0 || name.Length > 120 || name[0] == '.' ||
                name.EndsWith(".", StringComparison.Ordinal) || name.EndsWith(" ", StringComparison.Ordinal)) return false;
            foreach (char c in name) {
                if (c < 32 || "<>:\"\\|?*".IndexOf(c) >= 0) return false;
            }
            string stem = name.Split('.')[0].ToUpperInvariant();
            if (stem == "AUX" || stem == "CON" || stem == "PRN" || stem == "NUL" || stem == "CONIN$" || stem == "CONOUT$") return false;
            return !(stem.Length == 4 && (stem.StartsWith("COM") || stem.StartsWith("LPT")) &&
                     "0123456789\u00b9\u00b2\u00b3".IndexOf(stem[3]) >= 0);
        }

        private static bool LegalPath(string rel) {
            if (String.IsNullOrEmpty(rel) || rel.Length > 220) return false;
            foreach (string part in rel.Split('/')) if (!FlatName(part)) return false;
            return true;
        }

        private static FileSet ReadIndex(ZipArchive zip) {
            if (zip.Entries.Count < 4 || zip.Entries.Count > 2500) throw Bad("内置程序清单的数量异常。");
            var entries = new Dictionary<string, ZipArchiveEntry>(WindowsName);
            foreach (var item in zip.Entries) {
                if (!LegalPath(item.FullName) || entries.ContainsKey(item.FullName) ||
                    item.Length < 0 || item.Length > MaxFile) throw Bad("内置程序包包含无效文件。");
                entries.Add(item.FullName, item);
            }
            ZipArchiveEntry index;
            if (!entries.TryGetValue(IndexName, out index) || index.Length > 1024 * 1024)
                throw Bad("找不到内置校验清单。");
            var result = new FileSet();
            long total = 0;
            using (var input = new StreamReader(index.Open(), new UTF8Encoding(false, true), false)) {
                if (input.ReadLine() != "GTA6CLUB.APP/1\t" + Release.Version) throw Bad("内置版本与启动程序不匹配。");
                string row;
                while ((row = input.ReadLine()) != null) {
                    string[] parts = row.Split('\t');
                    long size;
                    if (parts.Length != 3 || !DigestText(parts[0]) ||
                        !Int64.TryParse(parts[1], NumberStyles.None, CultureInfo.InvariantCulture, out size) || size < 0 ||
                        !LegalPath(parts[2])) throw Bad("内置校验清单无效。");
                    string rel = parts[2]; ZipArchiveEntry item;
                    if (WindowsName.Equals(rel, IndexName) || result.Files.ContainsKey(rel) ||
                        !entries.TryGetValue(rel, out item) || item.FullName != rel || item.Length != size)
                        throw Bad("内置校验清单与文件内容不一致。");
                    result.Files.Add(rel, new Record { Hash = parts[0], Size = size, Zip = item });
                    for (int split = rel.LastIndexOf('/'); split > 0; split = rel.LastIndexOf('/',split-1))
                        result.Directories.Add(rel.Substring(0,split));
                    total += size;
                    if (total > MaxUnpacked) throw Bad("内置文件超过容量限制。");
                }
            }
            foreach (string folder in result.Directories)
                if (result.Files.ContainsKey(folder)) throw Bad("内置文件与目录同名。");
            if (result.Files.Count != entries.Count - 1 || !result.Files.ContainsKey(Shell) ||
                !result.Files.ContainsKey("desktop/backend.exe") || !result.Files.ContainsKey("ui/index.html"))
                throw Bad("启动程序不完整。");
            return result;
        }

        private static FileAttributes? Attributes(string path) {
            try { return File.GetAttributes(path); }
            catch (FileNotFoundException) { return null; }
            catch (DirectoryNotFoundException) { return null; }
        }

        private static bool IsDirectory(FileAttributes a) { return (a & FileAttributes.Directory) != 0; }
        private static bool IsLink(FileAttributes a) { return (a & FileAttributes.ReparsePoint) != 0; }

        private static string OrdinaryDirectory(string root) {
            var attr = Attributes(root);
            if (!attr.HasValue) { Directory.CreateDirectory(root); attr = File.GetAttributes(root); }
            if (!IsDirectory(attr.Value) || IsLink(attr.Value)) throw Bad("程序目录被链接或其他文件占用：" + root);
            return root;
        }

        private static bool TreeContainsOnly(FileSet set, string root, string rel) {
            string current = rel.Length == 0 ? root : Path.Combine(root,rel.Replace('/','\\'));
            foreach (string item in Directory.EnumerateFileSystemEntries(current)) {
                string name = Path.GetFileName(item);
                string child = rel.Length == 0 ? name : rel + "/" + name;
                var a = File.GetAttributes(item);
                if (IsLink(a)) return false;
                if (IsDirectory(a)) {
                    if (!set.Directories.Contains(child) || !TreeContainsOnly(set, root, child)) return false;
                } else if (!set.Files.ContainsKey(child)) return false;
            }
            return true;
        }

        private static bool Healthy(string folder, FileSet set) {
            var a = Attributes(folder);
            if (!a.HasValue) return false;
            if (!IsDirectory(a.Value) || IsLink(a.Value)) return false;
            if (!TreeContainsOnly(set, folder, "")) return false;
            foreach (var pair in set.Files) {
                string disk = Path.Combine(folder,pair.Key.Replace('/','\\'));
                var info = new FileInfo(disk);
                if (!info.Exists || info.Length != pair.Value.Size) return false;
                using (var hash = SHA256.Create())
                using (var r = new FileStream(disk, FileMode.Open, FileAccess.Read, FileShare.Read, 65536)) {
                    if (Hex(hash.ComputeHash(r)) != pair.Value.Hash) return false;
                }
            }
            return true;
        }

        private static void Materialize(string stage, FileSet set) {
            byte[] bytes = new byte[65536];
            foreach (var pair in set.Files) {
                string disk = Path.Combine(stage,pair.Key.Replace('/','\\'));
                Directory.CreateDirectory(Path.GetDirectoryName(disk));
                using(var raw = pair.Value.Zip.Open())
                using(var outFile = new FileStream(disk,FileMode.CreateNew,FileAccess.Write,FileShare.None,bytes.Length))
                using(var hash=SHA256.Create()) {
                    int got; long count = 0;
                    while ((got=raw.Read(bytes,0,bytes.Length))>0) {
                        count+=got;
                        if(count>pair.Value.Size) throw Bad("内置文件大小无效。");
                        hash.TransformBlock(bytes,0,got,bytes,0);
                        outFile.Write(bytes,0,got);
                    }
                    hash.TransformFinalBlock(bytes,0,0);
                    if(count!=pair.Value.Size || Hex(hash.Hash)!=pair.Value.Hash)
                        throw Bad("无法校验内置文件：" + pair.Key);
                }
            }
        }

        // Staging is private to this process; never follow an unexpected junction or symbolic link.
        private static void DiscardStage(string dir) {
            var a=Attributes(dir);
            if(!a.HasValue || !IsDirectory(a.Value) || IsLink(a.Value)) return;
            foreach(string p in Directory.EnumerateFileSystemEntries(dir)) {
                var f=File.GetAttributes(p);
                if(IsDirectory(f) && !IsLink(f)) DiscardStage(p);
                else if(IsDirectory(f)) Directory.Delete(p);
                else File.Delete(p);
            }
            Directory.Delete(dir);
        }

        // A running window can lock a damaged version's directory. Keep a small
        // neutral marker pointing at an independently verified repair in that case.
        private static string CurrentTarget(string root, string key) {
            string marker=Path.Combine(root,key+".generation");
            var attr=Attributes(marker);
            if(!attr.HasValue) return Path.Combine(root,key);
            if(IsDirectory(attr.Value) || IsLink(attr.Value)) throw Bad("启动缓存标记不是普通文件。");
            if(new FileInfo(marker).Length>40) return Path.Combine(root,key);
            string id=File.ReadAllText(marker,Encoding.ASCII).Trim();
            Guid parsed;
            return Guid.TryParseExact(id,"N",out parsed)
                ? Path.Combine(root,key+"-"+parsed.ToString("N")) : Path.Combine(root,key);
        }

        private static string PublishRepair(string root,string key,string id,string stage) {
            string repaired=Path.Combine(root,key+"-"+id);
            Directory.Move(stage,repaired);
            string marker=Path.Combine(root,key+".generation"), pending=Path.Combine(root,".select-"+id);
            try {
                File.WriteAllText(pending,id,Encoding.ASCII);
                if(Attributes(marker).HasValue) File.Replace(pending,marker,null);
                else File.Move(pending,marker);
            } finally {
                if(File.Exists(pending))File.Delete(pending);
            }
            return repaired;
        }

        private static string Prepare(string home, FileSet set) {
            string root=OrdinaryDirectory(Path.Combine(OrdinaryDirectory(Path.Combine(home,"GTA6Club")), "app"));
            // Leave room for the nested packaged shader paths on Windows file systems.
            string key=Release.Version+"-"+Release.PayloadHash.Substring(0,16);
            string target=CurrentTarget(root,key);
            if(Healthy(target,set)) return target;
            string suffix=Guid.NewGuid().ToString("N");
            string stage=Path.Combine(root,".prepare-"+suffix);
            string previous=Path.Combine(root,".replaced-"+suffix);
            bool moved=false;
            Directory.CreateDirectory(stage);
            try {
                Materialize(stage,set);
                var previousType=Attributes(target);
                if(previousType.HasValue) {
                    if(!IsDirectory(previousType.Value) || IsLink(previousType.Value))
                        return PublishRepair(root,key,suffix,stage);
                    try { Directory.Move(target,previous); }
                    catch(IOException) { return PublishRepair(root,key,suffix,stage); }
                    catch(UnauthorizedAccessException) { return PublishRepair(root,key,suffix,stage); }
                    moved=true;
                }
                try { Directory.Move(stage,target); }
                catch {
                    if(moved && !Attributes(target).HasValue) Directory.Move(previous,target);
                    throw;
                }
                // An unexpected file in a cache might belong to its owner. Keep the replaced
                // snapshot in the same app directory rather than deleting that file.
                return target;
            } finally {
                try { DiscardStage(stage); } catch(IOException) {} catch(UnauthorizedAccessException) {}
            }
        }

        // An updater waiting for the first new window can address that specific
        // process on rollback. The token determines a fixed name within Club's store.
        private static void AcknowledgeChild(string home, Process child) {
            string token=Environment.GetEnvironmentVariable("GTA6CLUB_UPDATE_ACK");
            string wanted=Environment.GetEnvironmentVariable("GTA6CLUB_UPDATE_TARGET");
            if(String.IsNullOrEmpty(token) || token.Length<24 || token.Length>64 ||
               !DigestText(token.PadRight(64,'0')) || !DigestText(wanted)) return;
            try {
                string dir=OrdinaryDirectory(Path.Combine(OrdinaryDirectory(Path.Combine(home,"GTA6Club")),"exe-updater"));
                string dest=Path.Combine(dir,token+".child.json");
                if(Attributes(dest).HasValue) return;
                string path=Path.Combine(dir,".child-"+Guid.NewGuid().ToString("N"));
                try {
                    long ticks=child.StartTime.ToUniversalTime().ToFileTimeUtc();
                    var culture=CultureInfo.InvariantCulture;
                    File.WriteAllText(path,"{\"pid\":"+child.Id.ToString(culture)+",\"startedTicks\":"+ticks.ToString(culture)+"}",new UTF8Encoding(false));
                    File.Move(path,dest);
                } finally {
                    if(File.Exists(path)) File.Delete(path);
                }
            } catch(IOException) {} catch(UnauthorizedAccessException) {} catch(InvalidOperationException) {} catch(System.ComponentModel.Win32Exception) {}
        }

        // Never overwrite the running image. Confirm the hashes of both files
        // before offering the player's last working copy on repeated cold-start failures.
        private static bool Recover(string home, string original) {
            if (!String.IsNullOrEmpty(Environment.GetEnvironmentVariable("GTA6CLUB_UPDATE_ACK"))) return false;
            string baseDir=Path.Combine(home,"GTA6Club");
            if(!Directory.Exists(baseDir)) return false;
            string folder=Path.Combine(OrdinaryDirectory(baseDir),"exe-updater");
            if(!Directory.Exists(folder)) return false;
            string meta=Path.Combine(OrdinaryDirectory(folder),"last-good.txt");
            string prior=Path.Combine(folder,"last-good.exe");
            if(!File.Exists(meta) || IsLink(File.GetAttributes(meta)) || new FileInfo(meta).Length>200 ||
               !File.Exists(prior) || IsLink(File.GetAttributes(prior))) return false;
            string[] record=File.ReadAllLines(meta);
            string version=Release.Version.TrimStart('v');
            if(record.Length!=3 || record[0]!=version || !DigestText(record[1]) || !DigestText(record[2]))return false;
            string count=Path.Combine(folder,"boot-"+version+".count");
            if(File.Exists(count) && (IsLink(File.GetAttributes(count)) || new FileInfo(count).Length>8)) return false;
            int attempts=0;
            if(File.Exists(count)) Int32.TryParse(File.ReadAllText(count),out attempts);
            File.WriteAllText(count,Math.Min(3,attempts+1).ToString(CultureInfo.InvariantCulture));
            if(attempts<2) return false;
            using(var hash=SHA256.Create())
            using(var current=File.OpenRead(original))
            using(var saved=File.OpenRead(prior)){
                if(Hex(hash.ComputeHash(current))!=record[1] || Hex(hash.ComputeHash(saved))!=record[2]) return false;
                // The prior EXE has its own embedded version and payload hash.
                // Its full digest was captured before update and verified above.
                if(MessageBox.Show("连续两次未能进入新版。现在打开上一个可用版本吗？存档和当前版本都会保留。",
                   Product,MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes)return false;
                Process.Start(new ProcessStartInfo(prior){UseShellExecute=false,WorkingDirectory=folder});
                return true;
            }
        }

        private static int Start() {
            string original=Path.GetFullPath(Assembly.GetExecutingAssembly().Location);
            string home=Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if(String.IsNullOrWhiteSpace(home)) home=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            home=Path.GetFullPath(home);
            try { if(Recover(home,original)) return 0; }
            catch(IOException) {} catch(UnauthorizedAccessException) {} catch(InvalidDataException) {}
            using(var file = new FileStream(original,FileMode.Open,FileAccess.Read,FileShare.Read,65536))
            using(var slice = OpenPayload(file))
            using(var zip = new ZipArchive(slice,ZipArchiveMode.Read,true))
            using(var lockHash=SHA256.Create())
            using(var mutex=new Mutex(false,@"Local\GTA6Club.Single."+Hex(lockHash.ComputeHash(Encoding.UTF8.GetBytes(home.ToUpperInvariant()))).Substring(0,24))) {
                var contents=ReadIndex(zip);
                bool locked=false;
                try {
                    try { locked=mutex.WaitOne(TimeSpan.FromSeconds(60)); }
                    catch(AbandonedMutexException) { locked=true; }
                    if(!locked) throw new IOException("上一次程序准备尚未结束，请稍后重试。");
                    string cwd=Prepare(home,contents);
                    var start=new ProcessStartInfo(Path.Combine(cwd,Shell)) { WorkingDirectory=cwd,UseShellExecute=false };
                    string[] args = Environment.GetCommandLineArgs();
                    if (args.Length == 2 && System.Text.RegularExpressions.Regex.IsMatch(args[1], @"\A--club-(play|safe|compat|map|[a-f0-9]{24})\z"))
                        start.Arguments = args[1];
                    start.EnvironmentVariables["GTA6CLUB_ENTRY_EXE"]=original;
                    start.EnvironmentVariables["GTA6CLUB_DISTRIBUTION"]="single";
                    using(var child=Process.Start(start)) { AcknowledgeChild(home,child); }
                } finally { if(locked)mutex.ReleaseMutex(); }
            }
            return 0;
        }

        [STAThread] private static int Main() {
            // This standalone bootstrap has no app.config. Enable modern .NET Framework
            // path handling before opening the package or creating its version directory.
            AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling", false);
            AppContext.SetSwitch("Switch.System.IO.BlockLongPaths", false);
            try { return Start(); }
            catch(Exception problem) {
                MessageBox.Show("GTA 6 Club 未能启动。\n\n"+problem.Message,Product,MessageBoxButtons.OK,MessageBoxIcon.Error);
                return 1;
            }
        }
    }
}


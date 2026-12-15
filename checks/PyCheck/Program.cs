using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Text.Json;
using Microsoft.Scripting;
using Microsoft.Scripting.Hosting;

return args.Length > 0 && args[0] == "syntax" ? Syntax(args[1..])
     : args.Length > 1 && args[0] == "run" ? Run(args[1], args[2..])
     : args.Length > 2 && args[0] == "api-dump" ? ApiDump(args[1..^1], args[^1])
     : Usage();

static int Usage()
{
    Console.Error.WriteLine("usage: PyCheck syntax <file.py>... | PyCheck api-dump <dll>... <out.json> | PyCheck run <file.py> [args]");
    return 2;
}

// Run a script on IronPython 2.7.12 with its standard library, like pyRevit does. The script's folder
// and IRONPYTHONPATH (os.pathsep-separated) are on sys.path. Returns the script's exit code.
static int Run(string file, string[] rest)
{
    var engine = IronPython.Hosting.Python.CreateEngine();
    var paths = engine.GetSearchPaths().ToList();
    paths.Add(Path.Combine(AppContext.BaseDirectory, "Lib"));
    paths.Add(Path.GetDirectoryName(Path.GetFullPath(file))!);
    foreach (var p in (Environment.GetEnvironmentVariable("IRONPYTHONPATH") ?? "").Split(Path.PathSeparator))
        if (p.Length > 0) paths.Add(p);
    engine.SetSearchPaths(paths);
    var sysScope = IronPython.Hosting.Python.GetSysModule(engine);
    var argv = new IronPython.Runtime.List();
    argv.append(file);
    foreach (var a in rest) argv.append(a);
    sysScope.SetVariable("argv", argv);
    var scope = engine.CreateScope();
    scope.SetVariable("__name__", "__main__");
    scope.SetVariable("__file__", Path.GetFullPath(file));
    try
    {
        engine.CreateScriptSourceFromFile(file, System.Text.Encoding.UTF8, SourceCodeKind.File).Execute(scope);
        return 0;
    }
    catch (IronPython.Runtime.Exceptions.SystemExitException ex)
    {
        object? otherCode;
        var code = ex.GetExitCode(out otherCode);
        if (otherCode != null) Console.WriteLine(otherCode);
        return code;
    }
    catch (Exception ex)
    {
        Console.WriteLine(engine.GetService<ExceptionOperations>().FormatException(ex));
        return 1;
    }
}

// Compile (not run) each script with IronPython 2.7, the engine pyRevit uses by default.
static int Syntax(string[] files)
{
    var engine = IronPython.Hosting.Python.CreateEngine();
    var failed = 0;
    foreach (var file in files)
    {
        var errors = new Collector();
        var source = engine.CreateScriptSourceFromFile(file, System.Text.Encoding.UTF8, SourceCodeKind.File);
        try { source.Compile(errors); }
        catch (Exception ex) { errors.Messages.Add($"{file}: {ex.Message}"); }
        if (errors.Messages.Count == 0) { Console.WriteLine($"OK    {file}"); continue; }
        failed++;
        foreach (var m in errors.Messages) Console.WriteLine($"ERROR {m}");
    }
    return failed == 0 ? 0 : 1;
}

// Read type and member names straight from the assembly metadata (no loading, no Revit needed).
static int ApiDump(string[] dlls, string outPath)
{
    var types = new SortedDictionary<string, SortedSet<string>>();
    foreach (var dll in dlls)
    {
        using var stream = File.OpenRead(dll);
        using var pe = new PEReader(stream);
        var md = pe.GetMetadataReader();
        foreach (var h in md.TypeDefinitions)
        {
            var t = md.GetTypeDefinition(h);
            var vis = t.Attributes & TypeAttributes.VisibilityMask;
            if (vis != TypeAttributes.Public && vis != TypeAttributes.NestedPublic) continue;
            var name = FullName(md, t);
            var members = types.TryGetValue(name, out var s) ? s : types[name] = new SortedSet<string>();
            foreach (var mh in t.GetMethods())
            {
                var m = md.GetMethodDefinition(mh);
                if ((m.Attributes & MethodAttributes.MemberAccessMask) != MethodAttributes.Public) continue;
                var n = md.GetString(m.Name);
                if (n.StartsWith("get_") || n.StartsWith("set_")) n = n[4..];
                else if (n.StartsWith("add_") || n.StartsWith("remove_")) continue;
                members.Add(n);
            }
            foreach (var fh in t.GetFields())
            {
                var f = md.GetFieldDefinition(fh);
                if ((f.Attributes & FieldAttributes.FieldAccessMask) == FieldAttributes.Public) members.Add(md.GetString(f.Name));
            }
            foreach (var eh in t.GetEvents()) members.Add(md.GetString(md.GetEventDefinition(eh).Name));
            foreach (var nh in t.GetNestedTypes()) members.Add(md.GetString(md.GetTypeDefinition(nh).Name));
        }
    }
    var json = types.ToDictionary(kv => kv.Key, kv => kv.Value.ToArray());
    File.WriteAllText(outPath, JsonSerializer.Serialize(json));
    Console.WriteLine($"{types.Count} public types -> {outPath}");
    return 0;
}

static string FullName(MetadataReader md, TypeDefinition t)
{
    var name = md.GetString(t.Name);
    var declaring = t.GetDeclaringType();
    if (!declaring.IsNil) return FullName(md, md.GetTypeDefinition(declaring)) + "+" + name;
    var ns = md.GetString(t.Namespace);
    return ns.Length > 0 ? ns + "." + name : name;
}

class Collector : ErrorListener
{
    public List<string> Messages { get; } = new();
    public override void ErrorReported(ScriptSource source, string message, SourceSpan span, int errorCode, Severity severity)
    {
        if (severity == Severity.Warning) return;
        Messages.Add($"{source.Path}:{span.Start.Line}:{span.Start.Column}: {message}");
    }
}

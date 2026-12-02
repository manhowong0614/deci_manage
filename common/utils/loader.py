from collections import defaultdict


SYS_CFGS = defaultdict(dict)


def register_cfg(module_name, item_name):
    def wrapper(enum_cls):
        func = getattr(enum_cls, "show", None)
        if not callable(func):
            raise NotImplementedError("show func is required!")
        mapping = enum_cls.show()
        mapping = {k: {'text': v} for k, v in mapping.items()}
        
        SYS_CFGS[module_name][item_name] = mapping
        return enum_cls

    return wrapper


def show_module_cfgs(module_names):
    if module_names == "all":
        return {f"{m}.{i}": infos for m, m_infos in SYS_CFGS.items() for i, infos in m_infos.items()}

    return {f"{m}.{i}": v for m in module_names.split(',') for i, v in SYS_CFGS[m].items()}


def show_item_cfgs(module_name, item_names):
    if item_names == "all":
        return {f"{module_name}.{i}": infos for i, infos in SYS_CFGS[module_name].items()}

    return {f"{module_name}.{i}": SYS_CFGS[module_name][i] for i in item_names.split(',') if i in SYS_CFGS[module_name]}

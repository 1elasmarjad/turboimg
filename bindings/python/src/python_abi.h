/* Python's stable ABI, written out so that building needs no Python headers and one binary serves every
 * Python from 3.10 on (not the free-threaded builds, whose objects are laid out differently). */
#include <stddef.h>
#include <stdint.h>

#ifdef _WIN32
#define API __declspec(dllimport)
#define EXPORT __declspec(dllexport)
int _fltused = 1; /* linked without a C runtime, which would define it */
#else
#define API
#define EXPORT __attribute__((visibility("default")))
#endif

typedef intptr_t Py_ssize_t;
typedef struct PyObject {
    Py_ssize_t refs;
    struct PyObject *type;
} PyObject;
typedef PyObject *(*PyCFunction)(PyObject *, PyObject *);
typedef struct { const char *name; PyCFunction fn; int flags; const char *doc; } PyMethodDef;
typedef struct { const char *name; int type; Py_ssize_t offset; int flags; const char *doc; } PyMemberDef;
typedef struct {
    const char *name; PyObject *(*get)(PyObject *, void *); int (*set)(PyObject *, PyObject *, void *); const char *doc; void *closure;
} PyGetSetDef;
typedef struct { PyObject base; void *init, *copy; Py_ssize_t index; } PyModuleDef_Base;
typedef struct {
    PyModuleDef_Base base; const char *name, *doc; Py_ssize_t size; PyMethodDef *methods;
    void *slots, *traverse, *clear, *free;
} PyModuleDef;
typedef struct { int slot; void *fn; } PyType_Slot;
typedef struct { const char *name; int size, itemsize; unsigned flags; PyType_Slot *slots; } PyType_Spec;

API extern PyObject PyTuple_Type, PyLong_Type, PyBytes_Type, PyByteArray_Type, PyFloat_Type, PyList_Type, _Py_NoneStruct, _Py_TrueStruct, _Py_FalseStruct;
API extern PyObject *PyExc_TypeError, *PyExc_ValueError, *PyExc_MemoryError, *PyExc_AttributeError;
API PyObject *PyModule_Create2(PyModuleDef *, int);
API int PyModule_AddObjectRef(PyObject *, const char *, PyObject *);
API PyObject *PyType_FromSpec(PyType_Spec *);
API PyObject *PyType_GenericAlloc(PyObject *, Py_ssize_t);
API void *PyType_GetSlot(PyObject *, int);
API PyObject *PyCFunction_NewEx(PyMethodDef *, PyObject *, PyObject *);
API PyObject *PyBytes_FromStringAndSize(const char *, Py_ssize_t);
API char *PyBytes_AsString(PyObject *);
API Py_ssize_t PyBytes_Size(PyObject *);
API char *PyByteArray_AsString(PyObject *);
API int PyArg_ParseTuple(PyObject *, const char *, ...);
API unsigned long long PyLong_AsUnsignedLongLongMask(PyObject *);
API long long PyLong_AsLongLongAndOverflow(PyObject *, int *);
API PyObject *PyLong_FromLong(long);
API PyObject *PyLong_FromLongLong(long long);
API PyObject *PyLong_FromUnsignedLongLong(unsigned long long);
API PyObject *PyFloat_FromDouble(double);
API double PyFloat_AsDouble(PyObject *);
API PyObject *PyTuple_New(Py_ssize_t);
API int PyTuple_SetItem(PyObject *, Py_ssize_t, PyObject *);
API PyObject *PyTuple_GetItem(PyObject *, Py_ssize_t);
API Py_ssize_t PyTuple_Size(PyObject *);
API PyObject *PyList_New(Py_ssize_t);
API int PyList_SetItem(PyObject *, Py_ssize_t, PyObject *);
API PyObject *PyList_GetItem(PyObject *, Py_ssize_t);
API Py_ssize_t PyList_Size(PyObject *);
API PyObject *PyObject_GetAttr(PyObject *, PyObject *);
API int PyObject_SetAttr(PyObject *, PyObject *, PyObject *);
API PyObject *PyObject_CallFunctionObjArgs(PyObject *, ...);
API PyObject *PyObject_CallMethodObjArgs(PyObject *, PyObject *, ...);
API PyObject *PyObject_CallObject(PyObject *, PyObject *);
API PyObject *PyUnicode_InternFromString(const char *);
API PyObject *PyErr_Occurred(void);
API void PyErr_Clear(void);
API void PyErr_SetString(PyObject *, const char *);
API int PyObject_AsReadBuffer(PyObject *, const void **, Py_ssize_t *);
API int PyObject_AsWriteBuffer(PyObject *, void **, Py_ssize_t *); /* kept for the stable ABI */
API PyObject *PyCapsule_New(void *, const char *, void (*)(PyObject *));
API void *PyCapsule_GetPointer(PyObject *, const char *);
API int PyGILState_Ensure(void);
API void PyGILState_Release(int);
API int PyCapsule_SetContext(PyObject *, void *);
API void *PyCapsule_GetContext(PyObject *);
API int PyArg_ParseTupleAndKeywords(PyObject *, PyObject *, const char *, char **, ...);
API int PyObject_RichCompareBool(PyObject *, PyObject *, int);
API void PyObject_GC_UnTrack(void *);
API void *PyMem_Malloc(size_t);
API void PyMem_Free(void *);
API PyObject *PyErr_NoMemory(void);
API void PyErr_Fetch(PyObject **, PyObject **, PyObject **);
API void PyErr_Restore(PyObject *, PyObject *, PyObject *);
API void *PyEval_SaveThread(void);
API void PyEval_RestoreThread(void *);
API void Py_IncRef(PyObject *);
API void Py_DecRef(PyObject *);

#define IS(o, T) ((o)->type == &T)
#define METH_VARARGS 1
#define METH_KEYWORDS 2
#define METH_NOARGS 4
#define METH_CLASS 16
#define METH_O 8
#define METH_FASTCALL 0x80

/* Slot numbers and member kinds, from typeslots.h and structmember.h. */
enum {
    MP_ASS_SUBSCRIPT = 3, MP_SUBSCRIPT = 5, SQ_LENGTH = 45, TP_CLEAR = 51, TP_DEALLOC = 52, TP_INIT = 60, TP_ITER = 62, TP_ITERNEXT = 63, TP_METHODS = 64, TP_NEW = 65,
    TP_TRAVERSE = 71, TP_MEMBERS = 72, TP_GETSET = 73, TP_FREE = 74,
};
enum { M_INT = 1, M_OBJECT = 6, M_BOOL = 14, M_LONGLONG = 17, M_SIZE = 19, READ_ONLY = 1 };
enum { CLOSED = 1 << 7 /* no making one from Python */, SUBCLASSES = 1 << 10, COLLECTED = 1 << 14 };

#define NONE (&_Py_NoneStruct)
static inline PyObject *keep(PyObject *o) { return Py_IncRef(o), o; }
static inline PyObject *keep_self(PyObject *o) { return keep(o); }
static inline void drop(PyObject **o) {
    PyObject *old = *o;
    *o = NULL;
    if (old) Py_DecRef(old);
}
/* The end of a deallocator. An instance of a type made at run time holds a reference to its type. */
static inline void free_object(PyObject *self) {
    PyObject *type = self->type;
    ((void (*)(void *))PyType_GetSlot(type, TP_FREE))(self);
    Py_DecRef(type);
}

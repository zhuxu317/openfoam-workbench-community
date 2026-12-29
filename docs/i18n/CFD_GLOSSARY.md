# CFD terminology

| Term | 简体中文 | Meaning / preservation rule |
| --- | --- | --- |
| Case | 算例 | Saved OpenFOAM case and its owned Workbench metadata; user case names stay literal. |
| System | 系统 | Workbench project card/module; distinct from the native `system/` directory. |
| body | 几何体 | Geometric solid/body, which may contain many faces. Not automatically a CFD region. |
| face (CAD) | 几何面 | A CAD surface face; distinct from a finite-volume mesh face. |
| face (mesh) | 网格面 | A discrete face between cells or on a boundary. |
| patch | 边界面组 | Named set of boundary mesh faces. Native patch names/types remain literal. |
| zone | 区域集合 | A named cellZone/faceZone/pointZone selection. Not a separate regional mesh/solver domain. |
| region | 区域 | A separately addressed OpenFOAM mesh/field domain; may represent a fluid or solid region. |
| domain | 计算域 | Physical/computational extent; does not imply one region or one body. |
| field | 场 | Scalar/vector/tensor data with native dimensions and patch entries. |
| residual | 残差 | Algebraic equation residual; a declining residual alone does not prove convergence. |
| convergence | 收敛性 | Requires residuals, balances and engineering quantities to be reviewed together. |
| steady iteration | 稳态迭代 | An iteration coordinate; not elapsed physical seconds. |
| pseudo-time | 伪时间 | Algorithmic progression, e.g. localEuler; not automatically physical time. |
| time step · deltaT | 时间步长 · deltaT | UI may explain it; serialized keyword remains `deltaT`. |
| mesh check | 网格检查 | A separate checkMesh result; successful startup does not establish quality. |
| solver | 求解器 | Application/model names such as simpleFoam, interFoam, kOmegaSST remain literal. |
| initial conditions | 初始条件 | Input fields under `0/`; not solved results. |
| boundary conditions | 边界条件 | Native types such as fixedValue and zeroGradient retain their identifiers. |

Japanese/Korean contributors should add reviewed equivalents to this glossary;
do not infer that support exists merely because font fallbacks or metadata exist.

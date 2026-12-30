import { setupText as tr } from '../utils/guidedSetup.js'

function lesson(id, model, text) {
  return Object.freeze({
    id, model,
    get title() { return tr(...text.title) },
    get brief() { return tr(...text.brief) },
    get scope() { return tr(...text.scope) },
    get steps() { return text.steps.map(pair => tr(...pair)) },
    get check() { return tr(...text.check) },
  })
}

export const projectTutorials = Object.freeze([
  lesson('electronics-cooling-ventola', 'cooling', {
    title: ['Ventola heat sink', 'Ventola 散热器'],
    scope: ['Heat transfer · trial', '共轭传热 · 短试算'],
    brief: ['Raise heating power to 70 W. Keep the inlet speed and check whether the maximum aluminium temperature stays below 85 °C.',
      '将散热器的加热功率改为 70 W，保持入口风速不变。请检查铝件的最高温度是否低于 85 °C。'],
    steps: [
      ['Find the air inlet and the heat source under the finned base.', '在示意图上找到进风口和翅片底板下方的加热面。'],
      ['Set total power to 70 W and keep the original inlet speed.', '将加热面的总功率从 56.64 W 改为 70 W，沿用入口风速。'],
      ['Select the maximum over the whole aluminium region and set the limit to 85 °C.', '选整个铝件的最高温度，将上限设为 85 °C。'],
      ['Check the FOAM preview, then confirm the mesh and ten-iteration trial separately.', '预览 FOAM 文件并核对监测范围。分别确认划网和 10 次迭代试算。'],
    ],
    check: ['Compare the monitored maximum with the aluminium log. Ten iterations cannot establish compliance.',
      '区分监测最高温度、铝区日志和近壁单元色图。10 次迭代无法判定是否达标。'],
  }),
  lesson('simple-rotor-tutorial', 'mixer', {
    title: ['Four-blade rotor', '四叶转子'],
    scope: ['Sliding mesh · trial', '滑动网格 · 短试算'],
    brief: ['Reverse the four-blade rotor to -60 rpm. Keep the tank wall fixed and compare velocity near the blade tips.',
      '将四叶转子改为 -60 rpm，比较反转前后叶尖附近的流速。保持罐壁静止。'],
    steps: [
      ['Locate the four radial blades, the circular sliding interface and the fixed outer wall.', '从中心向外辨认四片直叶、圆形滑动接口和固定罐壁。'],
      ['Keep +60 rpm as the baseline. Use -60 rpm for the reverse case.', '保留 +60 rpm 基准工况，在反转副本中设为 -60 rpm。'],
      ['Check the +Z axis and a signed angular speed of about −6.283 rad/s.', '核对 +Z 轴和角速度符号，反转约为 −6.283 rad/s。'],
      ['At the same elapsed time, compare each +X probe (30 and 42 mm) with its own baseline.', '按相同时刻，分别对比 +X 方向距轴心 30 mm 和 42 mm 的测点与各自的基准值。'],
    ],
    check: ['Check AMI coverage and continuity. Compare signed probe velocities at 0.05 s. Speed magnitude alone cannot show reversal.',
      '核对 AMI 接口覆盖和连续性，在 0.05 s 对比有正负号的测点速度。速度大小无法判断旋向。'],
  }),
  lesson('backward-step-teaching', 'backward_step', {
    title: ['Backward-facing step', '后向台阶'],
    scope: ['Turbulent flow', '湍流配置'],
    brief: ['Keep the step height at 12.7 mm. Set the inlet speed to 35 m/s and check for recirculation downstream.',
      '台阶高度保持 12.7 mm，把入口速度改为 35 m/s，检查下游回流。'],
    steps: [
      ['Find the abrupt expansion and mark the downstream lower wall.', '找到流道突然扩张的位置，标出下游底壁。'],
      ['Keep the 12.7 mm step and change the inlet speed from 44.2 to 35 m/s.', '保持台阶高 12.7 mm，将入口速度从 44.2 改为 35 m/s。'],
      ['Review the inlet k and ω values and the outlet kinematic pressure.', '复核入口湍流参数 k、ω 及出口运动学压力。'],
      ['Compare the six mesh blocks and eight boundary names before preparing the files.', '准备原生文件前，核对六个网格块和八个边界名称。'],
    ],
    check: ['Inspect the sign of downstream velocity near the lower wall. Residuals alone cannot locate reattachment.',
      '用下游近壁流向速度的正负识别回流。仅凭残差无法确定再附着位置。'],
  }),
  lesson('car-aero-tutorial', 'car_aero', {
    title: ['Car aerodynamics', '汽车外流'],
    scope: ['CAD & inlet study', '车身建模与来流配置'],
    brief: ['Set the inlet speed to 22 m/s. Keep the same car dimensions and reference area for a wake comparison.',
      '把入口风速改为 22 m/s，保留车身尺寸和参考面积，规划尾流对比。'],
    steps: [
      ['Identify the cabin and four stationary wheels. Keep the body length at 4.5 m.', '辨认车舱和四个静止车轮，保持车长 4.5 m。'],
      ['Compare a 22 m/s inlet with the 20 m/s baseline.', '以 20 m/s 为基准，将变体入口风速设为 22 m/s。'],
      ['Check the ground condition and keep the same 2.2 m² reference area.', '核对地面条件，保持两组参考面积均为 2.2 m²。'],
      ['Mark a plane behind the car and specify the same location for both cases.', '在车后画出尾流截面，为两组指定相同的位置。'],
    ],
    check: ['Confirm matching geometry, mesh resolution and force reference before comparing drag coefficients.',
      '比较阻力系数前，确认两组几何、网格分辨率和受力参考量一致。'],
  }),
  lesson('fm-cartons-tutorial', 'fire', {
    title: ['FM carton fire', 'FM 纸箱火灾'],
    scope: ['Historical inputs only', '历史输入 · 仅规划'],
    brief: ['Mark temperature probes between the four cartons and plan how to record heat release rate. Preserve the original FM inputs. Plan only.',
      '请在四个纸箱之间标出温度测点，梳理热释放率的记录方式。保留 FM 原始输入，仅规划。'],
    steps: [
      ['Locate two tiers of cartons and the 152.4 mm horizontal gap.', '找到两层共四个纸箱和 152.4 mm 的水平间隙。'],
      ['Under Acceptance, plan two gap probes and check their depth and height.', '在「验收目标」点「规划两层间隙测点」，确认高度和深度。'],
      ['Check how the gas, solid fuel and film regions connect in the archived FM files.', '在历史输入中核对气相、固体燃料和液膜区域的连接。'],
      ['Record the temperature sampling interval and the heat release integration region in the Plan.', '在方案里写明温度采样间隔与热释放率积分区域。'],
    ],
    check: ['Keep the archived FM FireFOAM files intact. Running this case on stock fireFoam requires a separate migration review.',
      '保留历史 FM FireFOAM 输入。若需改用标准版 fireFoam，须单独评估迁移。'],
  }),
  lesson('channel-teaching', 'channel', {
    title: ['Channel flow', '通道流'],
    scope: ['Inlet & flow rate · trial', '速度与流量 · 短试算'],
    brief: ['Keep the channel cross-section fixed. Use 0.025 m/s at the inlet and compare inlet and outlet flow.',
      '保持通道流截面尺寸，入口速度设为 0.025 m/s，比较进出口体积流量。'],
    steps: [
      ['Locate the inlet at −X and the outlet at +X. Verify the 40 × 10 mm cross-section.', '找到 −X 端入口和 +X 端出口，核对 40 × 10 mm 截面。'],
      ['Set the speed to 0.025 m/s and check for 0.60 L/min on this section.', '设入口速度为 0.025 m/s，核对当前截面对应的 0.60 L/min。'],
      ['Confirm the Plan and review the engineering settings before applying.', '确认方案，核对工程配置差异后再应用。'],
      ['In a supported environment, confirm the mesh and eight-step trial separately. Compare flow at both ends.', '在支持试算的环境中分别确认网格与 8 步试算，比较进出口流量。'],
    ],
    check: ['Use the same section for all three speeds. An eight-step trial cannot establish a steady pressure drop.',
      '三档速度对比需保持相同截面。8 步启动数据不能证明压降已稳定。'],
  }),
])

export function tutorialFor(id) {
  return projectTutorials.find(lesson => lesson.id === id)
}

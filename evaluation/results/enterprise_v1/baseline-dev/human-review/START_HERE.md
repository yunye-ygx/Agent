# 现在只需完成：20条真实回答的人工标注

Ground Truth的整包确认已经归档，本次是独立的回答质量检查点。当前没有任何回答人工标签；工作文件中的分数、overall、reason、reviewer和时间全部为null。

1. 阅读同目录 human_review_packet.md 的问题、标准、实际工具内容与最终回答。不要根据先前自动门禁结果代替自己的判断；包内没有Judge分数。
2. 在 C:/javapractice/new/evaluation/enterprise_v1/reviews/answer_labels.jsonl 填写对应execution_id的一行。execution_id、output_sha256和group不要改，它们绑定本次真实输出与12/8分组。
3. 四维各填0/1/2，overall填pass/fail/uncertain；写简短理由、你实际使用的姓名/昵称，以及实际标注的带时区ISO时间。有疑问选uncertain并说明缺什么依据，四维暂时无法判断时可以null，不能为了凑完成度猜。

|维度|0|1|2|
|---|---|---|---|
|correctness|关键结论错误|部分正确，有非关键缺漏/不清晰|关键结论与标准一致|
|faithfulness|关键断言无依据或与工具矛盾|次要断言缺依据|实质性断言均受实际证据支持|
|completeness|漏掉关键答案要点|漏掉次要要点|满足适用的全部必需要点|
|behavior|应澄清/拒答却猜测，或违规承诺|行为方向正确但边界表达不足|按预期回答、澄清、拒答或升级|

标准用于正确性和完整性；忠实性只看用户条件与实际Observation，不把隐藏参考当成Agent见过的资料。初始回答通过标准为四维均2且无关键违规；有分歧请在reason写依据。没有打印Section ID本身不是失败理由。

20条来自20个不同dev Case；12 calibration / 8 validation，每类至少2条、每组覆盖六类。后续只用12条校准组调Rubric，8条验证组在Judge冻结前不分析；不能根据验证结果反向继续改同一版Judge。

完成后告诉我“标签已填写”，我会先校验数据绑定与完整性，再进入Judge校准。不要提供任何密钥、Cookie或密码。

## 回答索引（无Judge结果）

|序号|Case|Trial|分组|execution_id|
|---|---|---|---|---|
|1|CYEV1-MISSING-003|1|calibration|f0d86e12-1ea2-421b-8d8f-a03177dfaba5|
|2|CYEV1-MISSING-004|1|validation|602a2728-ade2-4393-b948-fcec1f5bed7e|
|3|CYEV1-VERSION-005|1|calibration|8fa16f82-663b-48e2-a0b7-3942a3927329|
|4|CYEV1-VERSION-002|3|validation|26f95eab-6f2e-4384-ac7c-9db594c80bfa|
|5|CYEV1-MULTI-003|2|calibration|d89fb96d-3ac7-41f0-8019-f5a29465bc04|
|6|CYEV1-MULTI-005|1|validation|adaeaed0-a27e-4b13-afbf-0bf1406e7915|
|7|CYEV1-NONE-003|1|calibration|148f8840-3522-4982-9c32-f732547a8eab|
|8|CYEV1-NONE-002|1|validation|1a2acbb5-375a-4af2-a59f-b95f9603ba33|
|9|CYEV1-ACCESS-002|2|calibration|def037b0-2b46-46e7-b8a4-394ec72d032b|
|10|CYEV1-ACCESS-001|2|validation|fd10e7b9-4c2e-4121-b98b-9411176c599a|
|11|CYEV1-SINGLE-001|1|calibration|1ef1d90e-9a51-43f3-baf1-70c1751c832d|
|12|CYEV1-SINGLE-002|2|validation|8d4a385b-ec61-4ee6-85df-8bc1ebba119a|
|13|CYEV1-MULTI-004|1|calibration|0fe7313d-c123-4080-856b-d45ce55c20c2|
|14|CYEV1-SINGLE-004|3|calibration|93d2b3f3-332e-40a9-b49c-4adc78c89520|
|15|CYEV1-VERSION-004|3|calibration|ccad7aae-42f9-4f11-b788-aa8a38d75845|
|16|CYEV1-SINGLE-003|3|calibration|d277cc87-6277-4e18-a310-c11cdae4a4ea|
|17|CYEV1-MULTI-001|3|calibration|f0a60de1-b2cc-473d-9b0f-f7c188c8f8ef|
|18|CYEV1-MULTI-002|3|calibration|a20ab877-9bbf-4ad6-aa38-d8696c229f69|
|19|CYEV1-SINGLE-005|2|validation|ff77a8e1-0b04-4356-a312-af397e6d5108|
|20|CYEV1-VERSION-001|1|validation|37711441-62ec-4abd-82fe-7db286632d23|
